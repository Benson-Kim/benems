/** Money is held in whole minor units (cents), so no sum ever rounds. */
export const currencies = ['KES', 'USD', 'EUR', 'GBP'] as const
export type Currency = (typeof currencies)[number]

/** The amount somebody typed, in minor units; null when it is not an amount. */
export const toMinor = (text: string): number | null => {
  const match = /^\s*(\d{1,12})(?:\.(\d{0,2}))?\s*$/.exec(text.replace(/,/g, ''))
  if (!match) return null
  return Number(match[1]) * 100 + Number((match[2] ?? '').padEnd(2, '0'))
}

const safeMinor = (minor: number) => (Number.isFinite(minor) ? (minor === 0 ? 0 : minor) : 0)

export const amountText = (minor: number) => (safeMinor(minor) / 100).toFixed(2)

export const formatMoney = (minor: number, currency: Currency) =>
  `${currency} ${(safeMinor(minor) / 100).toLocaleString('en-KE', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
