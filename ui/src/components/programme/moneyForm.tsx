import type { ReactNode } from 'react'
import { SidePanel } from '@/components/ui/SidePanel'
import { labelClass } from '@/lib/formStyles'
import { label } from '@/lib/missions'
import { Button } from '@/components/ui/Button'
import { Select } from '@/components/ui/Select'

export function Field({ label: text, children }: { label: string; children: ReactNode }) {
  return (
    <label className="block space-y-1.5">
      <span className={labelClass}>{text}</span>
      {children}
    </label>
  )
}

export function Choice<T extends string>({ value, options, onChange }: { value: T; options: readonly T[]; onChange: (v: T) => void }) {
  return (
    <Select value={value} onChange={(v) => onChange(v as T)}>
      {options.map((o) => (
        <option key={o} value={o}>
          {o.length === 3 ? o : label(o)}
        </option>
      ))}
    </Select>
  )
}

export function Panel({ id, title, onClose, pending, isInFlight, blocked, children }: { id: string; title: string; onClose: () => void; pending: boolean; isInFlight?: () => boolean; blocked: boolean; children: ReactNode }) {
  const safeClose = () => {
    if (!pending && !isInFlight?.()) onClose()
  }
  return (
    <SidePanel
      open
      onClose={safeClose}
      title={title}
      footer={
        <>
          <Button type="button" disabled={pending} onClick={safeClose}>
            Cancel
          </Button>
          <Button type="submit" form={id} variant="primary" disabled={pending || blocked}>
            Save
          </Button>
        </>
      }
    >
      {children}
    </SidePanel>
  )
}

export function FormAlert({ error }: { error: string | null }) {
  if (!error || !error.trim()) return null
  return (
    <p role="alert" className="rounded-lg bg-danger/10 px-3 py-2 text-sm text-danger">
      {error}
    </p>
  )
}
