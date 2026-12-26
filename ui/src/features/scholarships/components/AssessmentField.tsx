import { inputClass } from '@/lib/formStyles'
import { Labelled } from './ruleFields'

export function AssessmentField({ value, onChange }: Readonly<{ value: string; onChange: (value: string) => void }>) {
  return (
    <Labelled label="Data protection assessment reference">
      <input className={inputClass} value={value} maxLength={64} autoComplete="off" onChange={(e) => onChange(e.target.value)} />
    </Labelled>
  )
}
