import { assertAllowed } from './permissions'
import { signedInUser } from './session'
import { triggerDownload } from './fileSave'

export type CsvValue = string | number | null

export interface CsvTable {
  header: readonly string[]
  rows: readonly (readonly CsvValue[])[]
}

// eslint-disable-next-line no-control-regex -- leading control characters are skipped by spreadsheets, so they are matched here
const formulaStart = /^[\s\u0000-\u001f\uFEFF]*[=+\-|@]/
const leadingTabOrReturn = /^[\t\r]/
/** A line break inside a cell followed by a formula starter, which some importers read as a new cell. */
const embeddedFormulaStart = /([\r\n])(?=[^\S\r\n]*[=+\-|@])/g
// eslint-disable-next-line no-control-regex -- control characters other than tab and line breaks are removed
const strayControls = /[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/g

/**
 * Makes text safe to open in a spreadsheet: drops NUL and other stray control characters, and puts an
 * apostrophe in front of anything a spreadsheet would run as a formula, at the start of the text and
 * after every line break.
 */
export function neutralizeFormula(value: string): string {
  const cleaned = value.replace(strayControls, '').replace(embeddedFormulaStart, "$1'")
  return formulaStart.test(cleaned) || leadingTabOrReturn.test(cleaned) ? `'${cleaned}` : cleaned
}

function cell(value: CsvValue): string {
  if (value === null) return ''
  const text = typeof value === 'string' ? neutralizeFormula(value) : String(value)
  return /[",\r\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text
}

export function toCsv({ header, rows }: CsvTable): string {
  return [header, ...rows].map((row) => row.map(cell).join(',')).join('\r\n')
}

export function downloadCsv(fileName: string, csv: string) {
  assertAllowed(signedInUser, 'export.request')
  triggerDownload(fileName, new Blob(['\uFEFF', csv], { type: 'text/csv;charset=utf-8' }))
}
