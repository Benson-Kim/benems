import type { RichText, TextBlock, TextList, TextListItem, TextRun } from '../api/types'
import { isAllowedLink } from './richText'

/** The part of the editor's own document that this app reads and writes. */
export interface EditorNode {
  type?: string
  attrs?: Record<string, unknown>
  marks?: { type: string; attrs?: Record<string, unknown> }[]
  text?: string
  content?: EditorNode[]
}

const LINE_BREAK: EditorNode = { type: 'hardBreak' }

function wordsToEditor({ text, bold, italic, link }: TextRun): EditorNode[] {
  const marks = [...(link ? [{ type: 'link', attrs: { href: link } }] : []), ...(bold ? [{ type: 'bold' }] : []), ...(italic ? [{ type: 'italic' }] : [])]
  return text.split('\n').flatMap((words, index) => [...(index ? [LINE_BREAK] : []), ...(words ? [{ type: 'text', text: words, ...(marks.length && { marks }) }] : [])])
}

const paragraph = (runs: readonly TextRun[]): EditorNode => ({ type: 'paragraph', content: runs.flatMap(wordsToEditor) })

function listToEditor({ ordered, start, items }: TextList): EditorNode {
  const content = items.map(({ runs, lists }) => ({ type: 'listItem', content: [paragraph(runs), ...lists.map(listToEditor)] }))
  return ordered ? { type: 'orderedList', attrs: { start }, content } : { type: 'bulletList', content }
}

function blockToEditor(block: TextBlock): EditorNode {
  if (block.kind === 'list') return listToEditor(block)
  return block.kind === 'heading' ? { ...paragraph(block.runs), type: 'heading', attrs: { level: block.level } } : paragraph(block.runs)
}

const plain = (text: string): TextRun => ({ text, bold: false, italic: false, link: '' })

/** An introduction as the editor opens it. In plain text an empty line starts a new paragraph. */
export function toEditor(introduction: string | RichText): EditorNode {
  const blocks: TextBlock[] =
    typeof introduction === 'string'
      ? introduction.split(/\n{2,}/).map((text) => ({ kind: 'paragraph', runs: text ? [plain(text)] : [] }))
      : introduction.blocks
  return { type: 'doc', content: blocks.length ? blocks.map(blockToEditor) : [paragraph([])] }
}

function runFrom({ type, text = '', marks = [] }: EditorNode): TextRun {
  const has = (name: string) => marks.some((mark) => mark.type === name)
  const address = marks.find((mark) => mark.type === 'link')?.attrs?.href
  return {
    text: type === 'hardBreak' ? '\n' : text,
    bold: has('bold'),
    italic: has('italic'),
    link: typeof address === 'string' && isAllowedLink(address) ? address : '',
  }
}

function runsFrom({ content = [] }: EditorNode): TextRun[] {
  const runs: TextRun[] = []
  for (const run of content.map(runFrom)) {
    const last = runs.at(-1)
    if (last && last.bold === run.bold && last.italic === run.italic && last.link === run.link) last.text += run.text
    else if (run.text) runs.push(run)
  }
  return runs
}

const isBlank = (runs: readonly TextRun[]) => runs.every(({ text }) => !text.trim())

function listFrom({ type, attrs, content = [] }: EditorNode): TextList[] {
  const items = content
    .map(({ content: [words = {}, ...inner] = [] }): TextListItem => ({ runs: runsFrom(words), lists: inner.flatMap(listFrom) }))
    .filter(({ runs, lists }) => !isBlank(runs) || lists.length)
  const ordered = type === 'orderedList'
  return items.length ? [{ kind: 'list', ordered, start: ordered && typeof attrs?.start === 'number' ? attrs.start : 1, items }] : []
}

function blockFrom(node: EditorNode): TextBlock[] {
  if (node.type === 'bulletList' || node.type === 'orderedList') return listFrom(node)
  const runs = runsFrom(node)
  if (isBlank(runs)) return []
  return [node.type === 'heading' ? { kind: 'heading', level: node.attrs?.level === 3 ? 3 : 2, runs } : { kind: 'paragraph', runs }]
}

/** What the editor holds, as it is saved: without empty lines, and as no text at all when nothing is written. */
export function fromEditor({ content = [] }: EditorNode): string | RichText {
  const blocks = content.flatMap(blockFrom)
  return blocks.length ? { blocks } : ''
}
