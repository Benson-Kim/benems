import { useId, type ReactNode } from 'react'
import { Button } from '@/components/ui/Button'
import { SidePanel } from '@/components/ui/SidePanel'
import { inputClass, labelClass } from '@/lib/formStyles'
import type { FormWrite } from '../hooks/useWrite'
import { MAX_COURSE } from '../model/validation'
import { ErrorNote } from './parts'

interface FormProps {
  id: string
  name: string
  form: FormWrite
  onSubmit: () => void
  children: ReactNode
}

export function PortalForm({ id, name, form, onSubmit, children }: Readonly<FormProps>) {
  return (
    <form
      id={id}
      noValidate
      aria-label={name}
      aria-busy={form.busy || undefined}
      className="space-y-4"
      onSubmit={(e) => {
        e.preventDefault()
        onSubmit()
      }}
    >
      <ErrorNote message={form.error} />
      <fieldset disabled={form.busy} className="min-w-0 space-y-4">
        {children}
      </fieldset>
      {form.modal}
    </form>
  )
}

interface DrawerProps {
  title: string
  subtitle: string
  action: string
  danger?: boolean
  canSubmit?: boolean
  form: FormWrite
  onSubmit: () => void
  onClose: () => void
  children: ReactNode
}

export function PortalDrawer({ title, subtitle, action, danger, canSubmit = true, form, onSubmit, onClose, children }: Readonly<DrawerProps>) {
  const formId = useId()
  return (
    <SidePanel
      open
      onClose={() => !form.busy && onClose()}
      title={title}
      subtitle={subtitle}
      footer={
        <>
          <Button disabled={form.busy} onClick={onClose}>
            Close
          </Button>
          <Button type="submit" form={formId} variant={danger ? 'danger' : 'primary'} disabled={!canSubmit || form.busy}>
            {form.busy ? 'Saving…' : action}
          </Button>
        </>
      }
    >
      <PortalForm id={formId} name={title} form={form} onSubmit={onSubmit}>
        {children}
      </PortalForm>
    </SidePanel>
  )
}

export function CourseField({ value, onChange }: Readonly<{ value: string; onChange: (value: string) => void }>) {
  return (
    <label className="block space-y-1.5">
      <span className={labelClass}>Course and college or university</span>
      <input
        className={inputClass}
        value={value}
        maxLength={MAX_COURSE}
        placeholder="For example, BSc Nursing, Moi University"
        onChange={(e) => onChange(e.target.value)}
      />
    </label>
  )
}
