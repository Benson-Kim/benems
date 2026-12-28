import { Checkbox } from '@/components/ui/Toggles'
import { labelClass } from '@/lib/formStyles'
import { shareFieldWords, type ShareField } from '../model/words'

interface Props {
  legend: string
  allowed: readonly ShareField[]
  chosen: readonly ShareField[]
  onChange: (fields: ShareField[]) => void
}

export function ShareFields({ legend, allowed, chosen, onChange }: Readonly<Props>) {
  const toggle = (field: ShareField, isOn: boolean) => onChange(allowed.filter((one) => (one === field ? isOn : chosen.includes(one))))
  return (
    <fieldset className="space-y-2">
      <legend className={labelClass}>{legend}</legend>
      {allowed.map((field) => (
        <Checkbox key={field} label={shareFieldWords[field]} checked={chosen.includes(field)} onChange={(e) => toggle(field, e.target.checked)} />
      ))}
    </fieldset>
  )
}
