import { assertAllowed } from './permissions'
import { signedInUser } from './session'

export type CsvValue = string | number | null

export interface CsvTable {
  header: readonly string[]
  rows: readonly (readonly CsvValue[])[]
}

const formulaStart = /^\s*[=+\-|@\t\r]/

/** Prefixes text a spreadsheet would run as a formula with an apostrophe, so it opens as plain text. */
export const neutralizeFormula = (value: string): string => (formulaStart.test(value) ? `'${value}` : value)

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
  const url = URL.createObjectURL(new Blob(['﻿', csv], { type: 'text/csv;charset=utf-8' }))
  const link = document.createElement('a')
  link.href = url
  link.download = fileName
  link.style.display = 'none'
  document.body.appendChild(link)
  link.click()
  link.remove()
  setTimeout(() => URL.revokeObjectURL(url), 10_000)
}
