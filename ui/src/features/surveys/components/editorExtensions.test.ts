import { Editor, getSchema, type JSONContent } from '@tiptap/core'
import { EditorState } from '@tiptap/pm/state'
import { describe, expect, it } from 'vitest'
import type { RichText, TextList } from '../api/types'
import { fromEditor, toEditor, type EditorNode } from '../model/editorDocument'
import { aRun } from '../testRecords'
import { chipsIn, editorExtensions } from './editorExtensions'

const schema = getSchema(editorExtensions)
const opened = (introduction: string | RichText) => {
  const doc = schema.nodeFromJSON(toEditor(introduction) as JSONContent)
  doc.check()
  return doc
}
const savedAgain = (introduction: string | RichText) => fromEditor(opened(introduction).toJSON() as EditorNode)
const paragraph = (...runs: Parameters<typeof aRun>[0][]) => ({ kind: 'paragraph' as const, runs: runs.map(aRun) })
const nested = (levels: number): TextList => ({ kind: 'list', ordered: false, start: 1, items: [{ runs: [aRun({ text: `level ${levels}` })], lists: levels > 1 ? [nested(levels - 1)] : [] }] })

describe('an introduction opened in the editor and saved again', () => {
  it('is the same document', () => {
    const text: RichText = {
      blocks: [
        { kind: 'heading', level: 3, runs: [aRun({ text: 'Welcome' })] },
        paragraph({ text: 'We help ' }, { text: '{helped}', bold: true, italic: true }, { text: ' people.\nThank you.' }),
        paragraph({ text: 'bold link', bold: true, link: 'https://example.org' }, { text: ' and ' }, { text: 'mail', link: 'mailto:help@example.org' }),
        { kind: 'list', ordered: true, start: 4, items: [{ runs: [aRun({ text: 'four' })], lists: [nested(2)] }, { runs: [aRun({ text: 'five' })], lists: [] }] },
      ],
    }
    expect(savedAgain(text)).toEqual(text)
  })

  it('keeps the words, line breaks and numbers typed in plain text', () => {
    expect(savedAgain('Dear all,\nwelcome.\n\n1. First\n2. Second')).toEqual({ blocks: [paragraph({ text: 'Dear all,\nwelcome.' }), paragraph({ text: '1. First\n2. Second' })] })
  })

  it.each<string | RichText>(['', { blocks: [] }, { blocks: [paragraph({ text: '  ' })] }, { blocks: [{ kind: 'list', ordered: false, start: 1, items: [{ runs: [], lists: [] }] }] }])('is no text at all when nothing is written: %j', (text) => {
    expect(savedAgain(text)).toBe('')
  })

  it('loses a link that is not allowed, and keeps its words', () => {
    const doc = { type: 'doc', content: [{ type: 'paragraph', content: [{ type: 'text', text: 'here', marks: [{ type: 'link', attrs: { href: 'javascript:alert(1)' } }] }] }] }
    expect(fromEditor(doc)).toEqual({ blocks: [paragraph({ text: 'here' })] })
  })
})

describe('the chips of figures', () => {
  const shown = (introduction: string | RichText) => {
    const doc = opened(introduction)
    return chipsIn(doc, new Set(['helped']))
      .find()
      .map(({ from, to }) => doc.textBetween(from, to))
  }

  it('stand on known names only', () => {
    expect(shown('We help {helped} people, {nobody} and {{helped}}.\nAgain {helped}')).toEqual(['{helped}', '{helped}'])
  })

  it('stand on a name whose formatting changes halfway, also in a list', () => {
    const item = { runs: [aRun({ text: 'All {hel' }), aRun({ text: 'ped}', bold: true })], lists: [] }
    expect(shown({ blocks: [{ kind: 'list', ordered: false, start: 1, items: [item] }] })).toEqual(['{helped}'])
  })
})

describe('editing', () => {
  const editing = (introduction: string | RichText) => new Editor({ element: null, injectCSS: false, extensions: editorExtensions, content: toEditor(introduction) as JSONContent })
  const saved = (editor: Editor) => fromEditor(editor.getJSON() as EditorNode)

  it('lets no list go deeper than the server takes', () => {
    const state = EditorState.create({ doc: opened('one'), plugins: editing('one').extensionManager.plugins })
    const changes = (levels: number) => state.applyTransaction(state.tr.replaceWith(0, state.doc.content.size, opened({ blocks: [nested(levels)] }).content)).transactions.length
    expect([changes(3), changes(4)]).toEqual([1, 0])
  })

  it('adds a figure at the cursor, in the formatting that is there', () => {
    const editor = editing({ blocks: [paragraph({ text: 'We help  people', bold: true })] })
    editor.chain().setTextSelection(9).insertContent({ type: 'text', text: '{helped}' }).run()
    expect(JSON.stringify(saved(editor))).toContain('We help {helped} people')
  })

  it('turns a list item into a heading and back into plain words', () => {
    const editor = editing('one')
    editor.chain().setTextSelection(2).toggleBulletList().run()
    expect(saved(editor)).toEqual({ blocks: [{ kind: 'list', ordered: false, start: 1, items: [{ runs: [aRun({ text: 'one' })], lists: [] }] }] })
    editor.chain().toggleHeading({ level: 2 }).run()
    expect(saved(editor)).toEqual({ blocks: [{ kind: 'heading', level: 2, runs: [aRun({ text: 'one' })] }] })
    editor.chain().toggleHeading({ level: 2 }).run()
    expect(saved(editor)).toEqual({ blocks: [paragraph({ text: 'one' })] })
  })

  it('links only to an address that is allowed', () => {
    const editor = editing('here')
    editor.chain().selectAll().setLink({ href: 'javascript:alert(1)' }).run()
    expect(saved(editor)).toEqual({ blocks: [paragraph({ text: 'here' })] })
    editor.chain().selectAll().setLink({ href: 'https://example.org' }).run()
    expect(saved(editor)).toEqual({ blocks: [paragraph({ text: 'here', link: 'https://example.org' })] })
  })
})
