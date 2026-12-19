import type { ReactNode } from 'react'
import { SidePanel } from '@/components/ui/SidePanel'
import { ModalButton } from '@/components/ui/Modal'
import { inputClass, labelClass } from '@/lib/formStyles'
import { label } from '@/lib/missions'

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
    <select className={inputClass} value={value} onChange={(e) => onChange(e.target.value as T)}>
      {options.map((o) => (
        <option key={o} value={o}>
          {o.length === 3 ? o : label(o)}
        </option>
      ))}
    </select>
  )
}

export function Panel({ id, title, onClose, pending, blocked, children }: { id: string; title: string; onClose: () => void; pending: boolean; blocked: boolean; children: ReactNode }) {
  return (
    <SidePanel
      open
      onClose={onClose}
      title={title}
      footer={
        <>
          <ModalButton type="button" onClick={onClose}>
            Cancel
          </ModalButton>
          <ModalButton type="submit" form={id} variant="primary" disabled={pending || blocked}>
            Save
          </ModalButton>
        </>
      }
    >
      {children}
    </SidePanel>
  )
}

export function FormAlert({ error }: { error: string | null }) {
  if (!error) return null
  return (
    <p role="alert" className="rounded-lg bg-danger/10 px-3 py-2 text-sm text-danger">
      {error}
    </p>
  )
}
