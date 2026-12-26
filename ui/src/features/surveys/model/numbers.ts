const NUMBER = /^-?[0-9]{1,12}(\.[0-9]{1,4})?$/
const DAY = /^[0-9]{4}-[0-9]{2}-[0-9]{2}$/

/** A number as ten-thousandths, so that 16 digits compare exactly. Null when it is not written as the server takes it. */
export function parseNumber(text: string): bigint | null {
  if (!NUMBER.test(text)) return null
  const [whole, fraction = ''] = text.replace('-', '').split('.')
  const size = BigInt(whole + fraction.padEnd(4, '0'))
  return text.startsWith('-') ? -size : size
}

/** The number with exactly `scale` digits after the point. */
export function writeNumber(value: bigint, scale: number): string {
  const size = (value < 0n ? -value : value).toString().padStart(5, '0')
  const whole = size.slice(0, -4)
  const fraction = size.slice(-4, size.length - 4 + scale)
  return `${value < 0n ? '-' : ''}${whole}${scale ? `.${fraction}` : ''}`
}

export function isDay(text: string): boolean {
  if (!DAY.test(text) || text.startsWith('0000')) return false
  const at = new Date(`${text}T00:00:00Z`)
  return !Number.isNaN(at.getTime()) && at.toISOString().startsWith(text)
}
