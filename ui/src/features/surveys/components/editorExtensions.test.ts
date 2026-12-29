import { Editor, getSchema, type JSONContent } from '@tiptap/core'
import type { Node } from '@tiptap/pm/model'
import { EditorState, TextSelection } from '@tiptap/pm/state'
import { describe, expect, it } from 'vitest'
import type { RichText, TextList } from '../api/types'
import { fromEditor, toEditor, type EditorNode } from '../model/editorDocument'
import { aRun } from '../testRecords'
import { chipsIn, copied, editorExtensions, pasted } from './editorExtensions'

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

describe('copying and pasting within the editor', () => {
  const bullets = (...items: TextList['items']): TextList => ({ kind: 'list', ordered: false, start: 1, items })
  const three = { runs: [aRun({ text: 'Three', bold: true }), aRun({ text: ' here', link: 'https://example.org' })], lists: [] }
  const four = { runs: [aRun({ text: 'Four' })], lists: [] }
  const lists = opened({ blocks: [bullets({ runs: [aRun({ text: 'One' })], lists: [bullets({ runs: [aRun({ text: 'Two' })], lists: [bullets(three, four)] })] })] })

  const placeOf = (doc: Node, words: string): number => {
    let place = -1
    doc.descendants((node, at) => {
      if (node.text?.includes(words)) place = at + node.text.indexOf(words)
    })
    return place
  }
  const between = (first: string, last: string) => JSON.stringify(copied(lists.slice(placeOf(lists, first), placeOf(lists, last) + last.length, true)).toJSON())
  const pastedInto = (doc: Node, place: number, written: string) => pasted(EditorState.create({ doc, selection: TextSelection.create(doc, place) }), written)
  const intoEmpty = (written: string) => {
    const change = pastedInto(opened(''), 1, written)
    return change && fromEditor(change.doc.toJSON() as EditorNode)
  }

  it('brings items of an inner list as a list of their own, with their formatting', () => {
    expect(intoEmpty(between('Three', 'Four'))).toEqual({ blocks: [bullets(three, four)] })
  })

  it('brings words of an inner item as words, with their formatting', () => {
    expect(intoEmpty(between('Three', ' here'))).toEqual({ blocks: [paragraph(...three.runs)] })
  })

  it('brings items of two levels with everything they say', () => {
    const saved = JSON.stringify(intoEmpty(between('Two', 'Four')))
    for (const kept of ['"Two"', '"Three","bold":true', '"https://example.org"', '"Four"', '"kind":"list"']) expect(saved).toContain(kept)
  })

  it('takes nothing that an introduction cannot hold, so that the words are pasted instead', () => {
    const doc = opened({ blocks: [nested(2)] })
    expect(pastedInto(doc, placeOf(doc, 'level 1') + 7, JSON.stringify(lists.slice(0, lists.content.size).toJSON()))).toBeNull()
    const numbered = (start: unknown) => ({ content: [{ type: 'orderedList', attrs: { start }, content: [{ type: 'listItem', content: [{ type: 'paragraph' }] }] }] })
    expect([1, 999].map((start) => intoEmpty(JSON.stringify(numbered(start))))).not.toContain(null)
    for (const other of ['{', 'null', '{"content":[{"type":"image"}]}', ...[0, 1000, 2.5, '1', null].map((start) => JSON.stringify(numbered(start)))]) expect(intoEmpty(other)).toBeNull()
  })

  it.each([undefined, null, 5, 'javascript:alert(1)'])('draws a pasted link to %j without its address', (href) => {
    const link = schema.marks.link.create({ href })
    expect(JSON.stringify(link.type.spec.toDOM?.(link, true))).toContain('"href":""')
  })
})
