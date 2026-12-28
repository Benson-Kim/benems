import type { Definition, Figure } from '../api/types'

// Double braces repeat an earlier answer, so a figure's braces stand alone.
const MENTION = /(?<!\{)\{([^{}\n]{1,64})\}(?!\})/g

export const mentionOf = ({ key }: Pick<Figure, 'key'>): string => `{${key}}`

export const namesFigure = ({ introduction, questions }: Definition): boolean =>
  [introduction, ...questions.flatMap(({ label, help_text }) => [label, help_text])].some((text) => text.match(MENTION))

/** `definition` with today's figures written out, as the server does when a campaign opens. */
export function withFigures(definition: Definition, figures: readonly Figure[]): Definition {
  const words = new Map(figures.map((figure) => [figure.key, figure.words]))
  const write = (text: string) => text.replace(MENTION, (mention, key: string) => words.get(key) ?? mention)
  return {
    ...definition,
    introduction: write(definition.introduction),
    questions: definition.questions.map((question) => ({ ...question, label: write(question.label), help_text: write(question.help_text) })),
  }
}
