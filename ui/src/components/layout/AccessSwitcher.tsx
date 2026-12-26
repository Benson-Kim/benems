import { useId, useState, type FormEvent } from 'react'
import { ActionNotice } from '@/components/ui/ActionNotice'
import { Button } from '@/components/ui/Button'
import { SidePanel } from '@/components/ui/SidePanel'
import { authApi } from '@/lib/authApi'
import { formatDate } from '@/lib/dates'
import { UserFacingError } from '@/lib/errors'
import { scopeLabel } from '@/lib/scopeKinds'
import { useSignedInUser, type AccessChoice } from '@/lib/session'

/** Loads the home page anew: whatever was read under the previous access leaves memory with the old page. */
const startAgain = () => window.location.assign(import.meta.env.BASE_URL)

interface AccessFormProps {
  choices: readonly AccessChoice[]
  activeId: string | null
  onCancel: () => void
  choose?: (grantId: string) => Promise<void>
  onChosen?: () => void
}

export function AccessForm({ choices, activeId, onCancel, choose = authApi.chooseAccess, onChosen = startAgain }: Readonly<AccessFormProps>) {
  const name = useId()
  const [selected, setSelected] = useState(activeId)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (busy || !selected || selected === activeId) return
    setBusy(true)
    setProblem(null)
    try {
      await choose(selected)
      // Still busy: the page is about to be replaced
      onChosen()
    } catch (error) {
      setProblem(error instanceof UserFacingError ? error.message : 'Your access could not be switched. Try again.')
      setBusy(false)
      // The list may be out of date, for example when the chosen access has just ended
      void authApi.refreshIdentity().catch(() => undefined)
    }
  }

  return (
    <form onSubmit={(event) => void submit(event)} className="space-y-4">
      <p className="text-sm text-ink-soft">
        You work under one access at a time. Switching opens the home page, and anything you have typed but not saved is lost.
      </p>
      <div role="radiogroup" aria-label="Access" className="space-y-2">
        {choices.map((choice) => (
          <label key={choice.id} className="radio-label !flex w-full rounded-lg border border-line px-3 py-2.5 has-[:checked]:border-action">
            <input
              type="radio"
              name={name}
              value={choice.id}
              className="radio-input"
              checked={selected === choice.id}
              disabled={busy}
              onChange={() => setSelected(choice.id)}
            />
            <span className="radio-ring" aria-hidden="true">
              <span className="radio-dot" />
            </span>
            <span className="min-w-0 flex-1">
              <span className="block text-sm font-medium text-ink">{choice.role}</span>
              <span className="block break-words text-ink-soft">{scopeLabel(choice)}</span>
              {choice.hasSafeguardingGrant && <span className="block text-ink-soft">Includes safeguarding records</span>}
              {choice.expiresAt && <span className="block text-ink-soft">Until {formatDate(choice.expiresAt)}</span>}
            </span>
            {choice.id === activeId && <span className="shrink-0 text-[11px] font-medium text-action">In use</span>}
          </label>
        ))}
      </div>
      <ActionNotice notice={problem ? { tone: 'alert', text: problem } : null} />
      <div className="flex justify-end gap-2">
        <Button onClick={onCancel} disabled={busy}>
          Cancel
        </Button>
        <Button type="submit" variant="primary" disabled={busy || !selected || selected === activeId}>
          {busy ? 'Switching…' : 'Switch access'}
        </Button>
      </div>
    </form>
  )
}

export function AccessSwitcher({ open, onClose }: Readonly<{ open: boolean; onClose: () => void }>) {
  const { choices, activeGrantId } = useSignedInUser()
  return (
    <SidePanel open={open} onClose={onClose} title="Switch access">
      <AccessForm key={activeGrantId} choices={choices} activeId={activeGrantId} onCancel={onClose} />
    </SidePanel>
  )
}

/** Says that the session moved to another access, so nobody goes on under one without knowing it. */
export function AccessReplacedNotice() {
  const { accessReplaced, activeGrantId, choices, role } = useSignedInUser()
  const [seen, setSeen] = useState<string | null>(null)
  if (!accessReplaced || seen === activeGrantId) return null
  const active = choices.find((choice) => choice.id === activeGrantId)
  return (
    <div role="alert" className="mb-4 flex items-center justify-between gap-3 rounded-lg bg-warning/10 px-3 py-2 text-sm text-ink">
      <p>
        The access you were using has ended. You are now working as {role}
        {active ? ` (${scopeLabel(active)})` : ''}.
      </p>
      <Button size="sm" onClick={() => setSeen(activeGrantId)}>
        OK
      </Button>
    </div>
  )
}
