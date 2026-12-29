import { Editor, getSchema, type JSONContent } from '@tiptap/core'
import type { Node } from '@tiptap/pm/model'
import { AllSelection, EditorState, TextSelection } from '@tiptap/pm/state'
import { describe, expect, it } from 'vitest'
import type { RichText, TextList } from '../api/types'
import { fromEditor, toEditor, type EditorNode } from '../model/editorDocument'
import { aRun } from '../testRecords'
import { chipsIn, copied, editorExtensions, linesPasted, pasted } from './editorExtensions'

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

describe('pasting', () => {
  const words = (text: string) => ({ runs: text ? [aRun({ text })] : [] })
  const line = (text: string) => ({ kind: 'paragraph' as const, ...words(text) })
  const heading = (text: string) => ({ kind: 'heading' as const, level: 2 as const, ...words(text) })
  const item = (text: string, ...lists: TextList[]) => ({ ...words(text), lists })
  const bullets = (...items: TextList['items']): TextList => ({ kind: 'list', ordered: false, start: 1, items })
  const numbers = (start: number, ...items: TextList['items']): TextList => ({ kind: 'list', ordered: true, start, items })

  const source = opened({
    blocks: [heading('Head'), line('Text'), numbers(3, item('Ff', bullets(item('Gg'), item('Hh', bullets(item('Ii'), item('Jj'))))), item('Kk')), line('Tail')],
  })
  const NAMES = ['Head', 'Text', 'Ff', 'Gg', 'Hh', 'Ii', 'Jj', 'Kk', 'Tail']

  /** The cursor stands at the bar. */
  const targets: Record<string, RichText> = {
    'an empty text': { blocks: [line('|')] },
    'a line': { blocks: [line('xx|yy')] },
    'the start of a line': { blocks: [line('aa'), line('|yy')] },
    'the end of a line': { blocks: [line('xx|'), line('zz')] },
    'a heading': { blocks: [heading('xx|yy')] },
    'level 1': { blocks: [bullets(item('xx|yy'), item('zz'))] },
    'level 1 above others': { blocks: [bullets(item('xx|', bullets(item('ss'))), item('zz'))] },
    'level 2': { blocks: [bullets(item('aa', bullets(item('xx|yy'), item('zz'))))] },
    'an empty item': { blocks: [bullets(item('aa', bullets(item('|'), item('zz'))))] },
    'level 3': { blocks: [bullets(item('aa', bullets(item('bb', bullets(item('xx|yy'), item('zz'))))))] },
  }

  const placeOf = (doc: Node, text: string): number => {
    let place = -1
    doc.descendants((node, at) => {
      if (node.text?.includes(text)) place = at + node.text.indexOf(text)
    })
    return place
  }
  const cursorIn = (target: RichText): EditorState => {
    const state = EditorState.create({ doc: opened(target) })
    const bar = placeOf(state.doc, '|')
    const change = state.tr.delete(bar, bar + 1)
    return state.apply(change.setSelection(TextSelection.create(change.doc, bar)))
  }
  const selected = (first: string, last: string) => source.slice(placeOf(source, first), placeOf(source, last) + last.length, true)
  const own = (state: EditorState, first: string, last: string) => pasted(state, JSON.stringify(copied(selected(first, last)).toJSON()))?.doc
  const fromElsewhere = (state: EditorState, text: string) => state.tr.replaceSelection(linesPasted(text, state.selection.$from)).doc

  /** `#` starts a heading, `•` or a number an item, and `[ ]` holds the items of a list. */
  const drawn = (node: Node | undefined): string => {
    const parts: string[] = []
    node?.forEach((child, _, index) => {
      if (child.isTextblock) parts.push((child.type.name === 'heading' ? '#' : '') + (child.textContent || '_'))
      else if (child.type.name === 'listItem') parts.push((node.type.name === 'orderedList' ? `${Number(node.attrs.start) + index}.` : '•') + drawn(child))
      else parts.push(`[${drawn(child)}]`)
    })
    return parts.join(' ')
  }

  it.each([
    ['Text', 'Text', 'a line', 'xxTextyy'],
    ['Gg', 'Gg', 'an empty text', 'Gg'],
    ['Gg', 'Gg', 'level 3', '[•aa [•bb [•xxGgyy •zz]]]'],
    ['Ii', 'Jj', 'an empty text', '[•Ii •Jj]'],
    ['Ii', 'Jj', 'a line', 'xx [•Ii •Jjyy]'],
    ['Ii', 'Jj', 'level 1', '[•xxIi •Jjyy •zz]'],
    ['Ii', 'Jj', 'level 3', '[•aa [•bb [•xxIi •Jjyy •zz]]]'],
    ['Ff', 'Hh', 'an empty text', '[3.Ff [•Gg •Hh]]'],
    ['Ff', 'Hh', 'the end of a line', 'xx [3.Ff [•Gg •Hh]] zz'],
    ['Ff', 'Hh', 'the start of a line', 'aa [3.Ff [•Gg •Hhyy]]'],
    ['Ff', 'Hh', 'a heading', '#xx [3.Ff [•Gg •Hhyy]]'],
    ['Ff', 'Hh', 'level 2', '[•aa [•xxFf [•Gg •Hhyy] •zz]]'],
    ['Ff', 'Hh', 'level 3', '[•aa [•bb [•xxFf •Gg •Hhyy •zz]]]'],
    ['Ff', 'Jj', 'an empty item', '[•aa [•Ff •Gg •Hh •Ii •Jj •zz]]'],
    ['Ff', 'Kk', 'a line', 'xx [3.Ff [•Gg •Hh [•Ii •Jj]] 4.Kkyy]'],
    ['Gg', 'Kk', 'an empty text', '[•Gg •Hh [•Ii •Jj] •Kk]'],
    ['Jj', 'Kk', 'level 1', '[•xxJj •Kkyy •zz]'],
    ['Head', 'Tail', 'an empty text', '#Head Text [3.Ff [•Gg •Hh [•Ii •Jj]] 4.Kk] Tail'],
    ['Text', 'Gg', 'level 1 above others', '[•xxText •Ff [•Gg] [•ss] •zz]'],
    ['Head', 'Text', 'level 2', '[•aa [•xxHead •Textyy •zz]]'],
  ])('what is copied from %s to %s goes into %s', (first, last, target, expected) => {
    expect(drawn(own(cursorIn(targets[target]), first, last))).toBe(expected)
  })

  it.each([
    ['an empty text', 'One Two'],
    ['a line', 'xxOne Twoyy'],
    ['level 1', '[•xxOne •Twoyy •zz]'],
    ['level 1 above others', '[•xxOne •Two [•ss] •zz]'],
    ['level 2', '[•aa [•xxOne •Twoyy •zz]]'],
    ['level 3', '[•aa [•bb [•xxOne •Twoyy •zz]]]'],
  ])('two lines from elsewhere go into %s', (target, expected) => {
    expect(drawn(fromElsewhere(cursorIn(targets[target]), 'One\r\n\r\nTwo\n'))).toBe(expected)
  })

  it('loses and doubles no word, whatever is selected and wherever it goes', () => {
    const levelsOf = (drawing: string) => {
      let open = 0
      return Math.max(...[...drawing].map((sign) => (open += sign === '[' ? 1 : sign === ']' ? -1 : 0)))
    }
    const wordsIn = (doc: Node) => doc.textBetween(0, doc.content.size, ' ').replaceAll(' ', '')
    for (const [target, text] of Object.entries(targets)) {
      const state = cursorIn(text)
      const [before, after] = wordsIn(opened(text)).split('|')
      NAMES.forEach((first, from) => {
        for (const last of NAMES.slice(from)) {
          const names = NAMES.slice(from, NAMES.indexOf(last) + 1)
          for (const doc of [own(state, first, last), fromElsewhere(state, names.join('\n'))]) {
            const about = `${first} to ${last} into ${target}: ${drawn(doc)}`
            expect(doc && wordsIn(doc), about).toBe(before + names.join('') + after)
            expect(drawn(doc), about).not.toContain('_')
            expect(levelsOf(drawn(doc)), about).toBeLessThanOrEqual(3)
            expect(() => doc?.check(), about).not.toThrow()
            const again = doc && fromEditor(doc.toJSON() as EditorNode)
            expect(again && drawn(opened(again)), about).toBe(drawn(doc))
          }
        }
      })
    }
  })

  it('goes over everything that is selected', () => {
    const doc = opened({ blocks: [line('aa'), bullets(item('bb'))] })
    const state = EditorState.create({ doc, selection: new AllSelection(doc) })
    expect([drawn(own(state, 'Ff', 'Hh')), drawn(fromElsewhere(state, 'One\nTwo'))]).toEqual(['[3.Ff [•Gg •Hh]]', 'One Two'])
  })

  it('keeps bold and links, also where the lists have to be flat', () => {
    const three = [aRun({ text: 'Three', bold: true }), aRun({ text: ' here', link: 'https://example.org' })]
    const doc = opened({ blocks: [bullets({ runs: three, lists: [bullets(item('Four'))] })] })
    const change = pasted(cursorIn(targets['level 3']), JSON.stringify(copied(doc.slice(3, doc.content.size - 5, true)).toJSON()))
    expect(drawn(change?.doc)).toBe('[•aa [•bb [•xxThree here •Fouryy •zz]]]')
    expect(JSON.stringify(fromEditor(change?.doc.toJSON() as EditorNode))).toContain(JSON.stringify(three).slice(1, -1))
  })

  it('writes words from elsewhere in the formatting at the cursor', () => {
    const state = cursorIn({ blocks: [paragraph({ text: 'xx|', bold: true })] })
    expect(fromEditor(fromElsewhere(state, 'One').toJSON() as EditorNode)).toEqual({ blocks: [paragraph({ text: 'xxOne', bold: true })] })
  })

  it('takes nothing that an introduction cannot hold', () => {
    const intoEmpty = (written: string) => pasted(cursorIn(targets['an empty text']), written)
    const numbered = (start: unknown) => JSON.stringify({ content: [{ type: 'orderedList', attrs: { start }, content: [{ type: 'listItem', content: [{ type: 'paragraph' }] }] }] })
    expect([1, 999].map((start) => intoEmpty(numbered(start)))).not.toContain(null)
    for (const other of ['{', 'null', '{"content":[{"type":"image"}]}', JSON.stringify({ content: [toEditor({ blocks: [nested(4)] }).content?.[0]] }), ...[0, 1000, 2.5, '1', null].map(numbered)]) expect(intoEmpty(other)).toBeNull()
  })

  it.each([undefined, null, 5, 'javascript:alert(1)'])('draws a pasted link to %j without its address', (href) => {
    const link = schema.marks.link.create({ href })
    expect(JSON.stringify(link.type.spec.toDOM?.(link, true))).toContain('"href":""')
  })
})
