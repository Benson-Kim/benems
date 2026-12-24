import { useId } from 'react'
import { inputClass, labelClass } from '@/lib/formStyles'
import type { MfaCodeKind } from '@/lib/authApi'

interface MfaCodeInputProps {
  kind: MfaCodeKind
  value: string
  onChange: (value: string) => void
  invalid: boolean
  disabled?: boolean
  autoFocus?: boolean
  describedBy?: string
}

export function MfaCodeInput({ kind, value, onChange, invalid, disabled, autoFocus, describedBy }: Readonly<MfaCodeInputProps>) {
  const id = useId()
  return (
    <div className="space-y-1.5">
      <label htmlFor={id} className={labelClass}>
        {kind === 'totp' ? '6-digit code from your authenticator app' : 'Recovery code'}
      </label>
      <input
        id={id}
        autoFocus={autoFocus}
        autoComplete="one-time-code"
        inputMode={kind === 'totp' ? 'numeric' : 'text'}
        maxLength={kind === 'totp' ? 6 : 32}
        spellCheck={false}
        autoCapitalize="characters"
        aria-invalid={invalid}
        aria-describedby={describedBy}
        className={`${inputClass} font-mono tracking-widest`}
        value={value}
        disabled={disabled}
        onChange={(e) => onChange(kind === 'totp' ? e.target.value.replace(/\D/g, '') : e.target.value)}
      />
    </div>
  )
}
