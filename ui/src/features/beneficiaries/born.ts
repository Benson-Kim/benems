export type BirthDetails = 'missing' | 'recorded' | 'verified'

/** The year stands alone where the day is not known, and is left to the server otherwise. */
export interface Born {
  readonly date: string | null
  readonly year: number | null
}

export interface TypedBirth {
  date: string
  year: string
  /** A date stands in the box that cannot be used. */
  isHeld: boolean
}

export const noBirth: TypedBirth = { date: '', year: '', isHeld: false }

const EARLIEST_YEAR = 1950

export const birthYearProblem = (year: number, thisYear = new Date().getFullYear()): string | null =>
  Number.isInteger(year) && year >= EARLIEST_YEAR && year <= thisYear ? null : `Enter the year of birth with four digits, from ${EARLIEST_YEAR} to ${thisYear}.`

/** Undefined when nothing was filled in, so what the server holds stays. */
export function bornOf({ date, year }: TypedBirth): Born | undefined {
  if (date) return { date, year: null }
  return year.trim() ? { date: null, year: Number(year) } : undefined
}

const REPLACED: Record<BirthDetails, string> = {
  missing: 'No date of birth is recorded now. “Save mine over it” records the one you typed.',
  recorded: 'A date of birth is recorded now. “Save mine over it” replaces it with the one you typed.',
  verified: 'The date of birth is confirmed from a document now. “Save mine over it” replaces it with the one you typed, and it then has to be confirmed again.',
}

/** What saving over a newer version does to the date of birth there. Null when none was typed. */
export function birthReplaced(typed: TypedBirth, known: BirthDetails | undefined): string | null {
  if (!typed.isHeld && !bornOf(typed)) return null
  const what = known ? REPLACED[known] : '“Save mine over it” also replaces any date of birth recorded now with the one you typed.'
  return `${what} “Load latest” drops what you typed.`
}

export function bornProblem(typed: TypedBirth): string | null {
  if (typed.isHeld) return 'Check the date of birth.'
  const born = bornOf(typed)
  if (!born) return null
  if (born.date) return Number(born.date.slice(0, 4)) >= EARLIEST_YEAR ? null : `The date of birth must be in ${EARLIEST_YEAR} or later.`
  return birthYearProblem(born.year ?? Number.NaN)
}

export const isSameBirth = (a: Born, b: Born | undefined) => a.date === b?.date && a.year === b.year
