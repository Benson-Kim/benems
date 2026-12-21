// Live input masks. Each takes whatever is in the field and returns the tidied text to put back.

/** Thousands commas and at most 2 decimals: "1234567.891" → "1,234,567.89". Commas are
 * stripped again on save (toMinor), and 12 whole digits is the most toMinor accepts. */
export function formatAmount(raw: string): string {
  const clean = raw.replace(/[^\d.]/g, '')
  if (!clean) return ''
  const [whole, ...rest] = clean.split('.')
  const grouped = whole.slice(0, 12).replace(/\B(?=(\d{3})+(?!\d))/g, ',')
  return rest.length ? `${grouped}.${rest.join('').slice(0, 2)}` : grouped
}

/** Whole numbers only: "1a2 3" → "123". */
export function formatCount(raw: string): string {
  return raw.replace(/\D/g, '').slice(0, 9)
}

/** Digits with at most `places` decimals and no commas, for scores such as grade points. */
export function formatDecimal(raw: string, places: number): string {
  const clean = raw.replace(/[^\d.]/g, '')
  const [whole, ...rest] = clean.split('.')
  return rest.length ? `${whole}.${rest.join('').slice(0, places)}` : whole
}

/** Kenyan mobile number as "+254 722 456 789". Accepts +254…, 254… or the local 0722… form.
 * While the country code or the leading 0 is still being typed it is shown as typed, so
 * typing "+254" key by key does not add a second 254. */
export function formatPhoneKE(raw: string): string {
  const digits = raw.replace(/\D/g, '')
  if (!digits) return ''
  if ('254'.startsWith(digits)) return `+${digits}`
  if (digits === '0') return digits
  const national = digits.replace(/^(254|0)/, '').slice(0, 9)
  const groups = [national.slice(0, 3), national.slice(3, 6), national.slice(6, 9)].filter(Boolean)
  return `+254 ${groups.join(' ')}`
}

/** onChange for an uncontrolled input (defaultValue): rewrites the field's text in place. */
export const maskWith =
  (mask: (raw: string) => string) =>
  (e: { currentTarget: HTMLInputElement }) => {
    e.currentTarget.value = mask(e.currentTarget.value)
  }

/** A date being typed as "DD / MM / YYYY": "15042025" → "15 / 04 / 2025". */
export function formatDateMask(raw: string): string {
  const d = raw.replace(/\D/g, '').slice(0, 8)
  const parts = [d.slice(0, 2), d.slice(2, 4), d.slice(4, 8)].filter(Boolean)
  return parts.join(' / ')
}
