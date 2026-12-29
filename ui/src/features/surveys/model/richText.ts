import type { RichText, TextBlock, TextList, TextRun } from '../api/types'
import { LIMITS } from './enums'

// The server refuses any other address. api/apps/surveys/domain/fixtures/rich_text_vectors.json holds both to one rule.
// The letters are written out, because ignoring case would also take look-alikes such as U+017F.
const LINK = /^(?:[Hh][Tt][Tt][Pp][Ss]?:\/\/[^\s\p{C}/?#@<>"{}\\]+(?:[/?#][^\s\p{C}<>"{}\\]*)?|[Mm][Aa][Ii][Ll][Tt][Oo]:[^\s\p{C}@<>"{}\\]+@[^\s\p{C}@<>"{}\\]+)$/u

export const isAllowedLink = (address: string): boolean => address.length <= LIMITS.link && LINK.test(address)

/** The address meant by what somebody typed, such as `example.org` or `help@example.org`, or null. */
export function linkFrom(typed: string): string | null {
  const address = typed.trim()
  const isEmail = /^[^\s@/:]+@[^\s@/]+\.[^\s@/]+$/.test(address)
  const isBare = /^[^\s/:@]+\.[^\s/:@]+(?::\d+)?(?:[/?#]|$)/.test(address)
  const meant = isEmail ? `mailto:${address}` : isBare ? `https://${address}` : address
  return isAllowedLink(meant) ? meant : null
}

const textOf = (runs: readonly TextRun[]): string => runs.map(({ text }) => text).join('')

const linesOfList = ({ items }: TextList): string[] => items.flatMap(({ runs, lists }) => [textOf(runs), ...lists.flatMap(linesOfList)])

/** The words of each paragraph, heading and list item, in reading order. Plain text comes back whole. */
export const linesOf = (text: string | RichText): string[] =>
  typeof text === 'string' ? [text] : text.blocks.flatMap((block) => (block.kind === 'list' ? linesOfList(block) : [textOf(block.runs)]))

/** How much of the limit a text uses, counted as the server does: it strips the ends of plain text only. */
export const lengthOf = (text: string | RichText): number => Array.from(typeof text === 'string' ? text.trim() : linesOf(text).join('\n')).length

type Write = (runs: TextRun[]) => TextRun[]

const listRewritten = (list: TextList, write: Write): TextList => ({
  ...list,
  items: list.items.map(({ runs, lists }) => ({ runs: write(runs), lists: lists.map((inner) => listRewritten(inner, write)) })),
})

const blockRewritten = (block: TextBlock, write: Write): TextBlock => (block.kind === 'list' ? listRewritten(block, write) : { ...block, runs: write(block.runs) })

/** The same document with the words of each line passed through `write`. */
export const rewritten = ({ blocks }: RichText, write: Write): RichText => ({ blocks: blocks.map((block) => blockRewritten(block, write)) })
