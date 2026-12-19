const DIGITS = '0123456789'.split('')

/** A number whose changing digits roll into place; screen readers get the plain value. */
export function Odometer({ value, className = '' }: { value: number | string; className?: string }) {
  const text = String(value)
  const chars = text.split('')
  return (
    <span className={`odo tabular-nums ${className}`}>
      <span className="sr-only">{text}</span>
      {chars.map((ch, i) => {
        // Keyed from the right, so the units stay the units when the number gains a digit.
        const key = chars.length - i
        if (!/\d/.test(ch)) return <span key={key} aria-hidden="true">{ch}</span>
        return (
          <span key={key} aria-hidden="true" className="odo-col">
            <span className="odo-strip" style={{ transform: `translateY(${-Number(ch) * 10}%)` }}>
              {DIGITS.map((n) => (
                <span key={n}>{n}</span>
              ))}
            </span>
          </span>
        )
      })}
    </span>
  )
}
