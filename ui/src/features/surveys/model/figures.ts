import type { Definition, Figure, TextRun } from '../api/types'
import { linesOf, rewritten } from './richText'

// Double braces repeat an earlier answer, so a figure's braces stand alone.
const MENTION = /(?<!\{)\{([^{}\n]{1,64})\}(?!\})/g

export const mentionOf = ({ key }: Pick<Figure, 'key'>): string => `{${key}}`

export interface Mention {
  name: string
  from: number
  to: number
}

export const mentionsIn = (line: string): Mention[] => Array.from(line.matchAll(MENTION), ({ 0: mention, 1: name, index }) => ({ name, from: index, to: index + mention.length }))

/** A figure is read across formatting, and its number looks like the figure's first character. */
export function fillRuns(runs: readonly TextRun[], words: ReadonlyMap<string, string>): TextRun[] {
  const line = runs.map(({ text }) => text).join('')
  const found = mentionsIn(line).filter(({ name }) => words.has(name))
  let start = 0
  return runs.flatMap((run) => {
    const end = start + run.text.length
    let at = start
    let text = ''
    for (const { name, from, to } of found) {
      if (from >= end || to <= start) continue
      text += line.slice(at, Math.max(at, from))
      if (from >= start) text += words.get(name)
      at = Math.min(to, end)
    }
    text += line.slice(at, end)
    start = end
    return text ? [{ ...run, text }] : []
  })
}

export const namesFigure = ({ introduction, questions }: Definition): boolean =>
  [...linesOf(introduction), ...questions.flatMap(({ label, help_text }) => [label, help_text])].some((text) => text.match(MENTION))

/** `definition` with today's figures written out, as the server does when a campaign opens. */
export function withFigures(definition: Definition, figures: readonly Figure[]): Definition {
  const words = new Map(figures.map((figure) => [figure.key, figure.words]))
  const write = (text: string) => text.replace(MENTION, (mention, key: string) => words.get(key) ?? mention)
  const { introduction } = definition
  return {
    ...definition,
    introduction: typeof introduction === 'string' ? write(introduction) : rewritten(introduction, (runs) => fillRuns(runs, words)),
    questions: definition.questions.map((question) => ({ ...question, label: write(question.label), help_text: write(question.help_text) })),
  }
}
