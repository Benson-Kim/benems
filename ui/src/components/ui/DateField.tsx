import { CalendarDays } from 'lucide-react'
import { inputClass } from '@/lib/formStyles'

interface Props {
  value: string
}

export function DateField({ value }: Props) {
  return (
    <div className="relative">
      <input readOnly value={value} className={`${inputClass} cursor-pointer pr-10`} />
      <CalendarDays className="pointer-events-none absolute right-3.5 top-1/2 size-4 -translate-y-1/2 text-ink-soft" />
    </div>
  )
}
