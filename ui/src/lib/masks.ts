// Live input masks. Each takes whatever is in the field and returns the tidied text to put back.

/** Thousands commas and at most 2 decimals: "1234567.891" → "1,234,567.89". Commas are
 * stripped again on save (toMinor), and 12 whole digits is the most toMinor accepts. */
export function formatAmount(raw: string): string {
  const clean = raw.replace(/[^\d.]/g, '')
  if (!clean) return ''
  const [rawWhole, ...rest] = clean.split('.')
  const whole = rawWhole ? rawWhole.replace(/^0+(?=\d)/, '') : rest.length ? '0' : ''
  const grouped = whole.slice(0, 12).replace(/\B(?=(\d{3})+(?!\d))/g, ',')
  return rest.length ? `${grouped}.${rest.join('').slice(0, 2)}` : grouped
}

/** Whole numbers only: "1a2 3" → "123". */
export function formatCount(raw: string): string {
  return raw.replace(/\D/g, '').replace(/^0+(?=\d)/, '').slice(0, 9)
}

/** Digits with at most `places` decimals and no commas, for scores such as grade points. */
export function formatDecimal(raw: string, places: number): string {
  const clean = raw.replace(/[^\d.]/g, '')
  if (!clean) return ''
  const [rawWhole, ...rest] = clean.split('.')
  const whole = (rawWhole ? rawWhole.replace(/^0+(?=\d)/, '') : rest.length ? '0' : '').slice(0, 12)
  if (places <= 0) return whole
  return rest.length ? `${whole}.${rest.join('').slice(0, places)}` : whole
}

/** Kenyan mobile number as "+254 722 456 789". Accepts +254…, 254…, 00254… or the local 0722… form.
 * While the country code or the leading 0 / 00254 is still being typed it is shown as typed, so
 * typing "+254" or "00254" key by key does not double or corrupt the prefix. */
export function formatPhoneKE(raw: string): string {
  const digits = raw.replace(/\D/g, '')
  if (!digits) return ''
  if ('254'.startsWith(digits)) return `+${digits}`
  if ('00254'.startsWith(digits)) return digits === '00254' ? '+254' : digits
  const national = digits.replace(/^(?:00?2540?|2540?|0)/, '').slice(0, 9)
  const groups = [national.slice(0, 3), national.slice(3, 6), national.slice(6, 9)].filter(Boolean)
  return groups.length ? `+254 ${groups.join(' ')}` : '+254'
}

/** A number that starts with another country's code keeps its digits; any other follows the Kenyan form. */
export function formatPhone(raw: string): string {
  const digits = raw.replace(/\D/g, '')
  const foreign = raw.trim().startsWith('+') && !digits.startsWith('254') && !'254'.startsWith(digits)
  return foreign ? `+${raw.replace(/[^\d ]/g, '').trimStart().slice(0, 20)}` : formatPhoneKE(raw)
}

/** onChange for an uncontrolled input (defaultValue): rewrites the field's text in place. */
export const maskWith =
  (mask: (raw: string) => string) =>
  (e: { currentTarget: HTMLInputElement }) => {
    const next = mask(e.currentTarget.value)
    if (next !== e.currentTarget.value) e.currentTarget.value = next
  }

/** A date being typed as "DD / MM / YYYY": "15042025" → "15 / 04 / 2025". */
export function formatDateMask(raw: string): string {
  const d = raw.replace(/\D/g, '').slice(0, 8)
  const parts = [d.slice(0, 2), d.slice(2, 4), d.slice(4, 8)].filter(Boolean)
  return parts.join(' / ')
}
