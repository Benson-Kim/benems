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

export function bornProblem(typed: TypedBirth): string | null {
  if (typed.isHeld) return 'Check the date of birth.'
  const born = bornOf(typed)
  if (!born) return null
  if (born.date) return Number(born.date.slice(0, 4)) >= EARLIEST_YEAR ? null : `The date of birth must be in ${EARLIEST_YEAR} or later.`
  return birthYearProblem(born.year ?? Number.NaN)
}

export const isSameBirth = (a: Born, b: Born | undefined) => a.date === b?.date && a.year === b.year
