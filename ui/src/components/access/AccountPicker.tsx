import { useEffect, useId, useRef, useState } from 'react'
import { Button } from '@/components/ui/Button'
import { accountSearchProblem, MAX_ACCOUNTS_FOUND, type AccessAdminApi, type FoundAccount } from '@/lib/accessAdmin'
import { nameOf, type Person } from '@/lib/accountPerson'
import { shown } from '@/lib/formErrors'
import { inputClass, labelClass } from '@/lib/formStyles'
import { useSubmitLock } from '@/lib/useSubmitLock'

interface Props {
  api: Pick<AccessAdminApi, 'findAccounts'>
  label: string
  value: Person | null
  disabled?: boolean
  /** Someone whose account is closed can be looked at, and cannot be given a role. */
  openOnly?: boolean
  onChange: (person: Person | null) => void
}

/** Finds one account by name or address. Every search is recorded, so it runs only when asked for. */
export function AccountPicker({ api, label, value, disabled = false, openOnly = false, onChange }: Readonly<Props>) {
  const inputId = useId()
  const errorId = useId()
  const [search, setSearch] = useState('')
  const [found, setFound] = useState<FoundAccount[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const { run, busy } = useSubmitLock()
  const input = useRef<HTMLInputElement>(null)
  const change = useRef<HTMLButtonElement>(null)
  const shouldMoveFocus = useRef(false)

  useEffect(() => {
    if (!shouldMoveFocus.current) return
    shouldMoveFocus.current = false
    ;(value ? change.current : input.current)?.focus()
  }, [value])

  const choose = (person: Person | null) => {
    shouldMoveFocus.current = true
    setSearch('')
    setFound(null)
    setError(null)
    onChange(person)
  }

  const find = () => {
    const problem = accountSearchProblem(search)
    setError(problem)
    if (problem) return
    void run(async () => setFound(await api.findAccounts(search))).catch((err: unknown) => {
      setFound(null)
      setError(shown(err, 'The search could not be made.'))
    })
  }

  if (value) {
    return (
      <div className="space-y-1">
        <p className={labelClass}>{label}</p>
        <div className="flex flex-wrap items-center gap-3">
          <p className="min-w-0 text-sm text-ink">
            <span className="font-medium">{nameOf(value)}</span>
            {value.name && value.email && <span className="break-all text-ink-soft"> · {value.email}</span>}
          </p>
          <Button ref={change} size="sm" disabled={disabled} aria-label={`Choose someone other than ${nameOf(value)}`} onClick={() => choose(null)}>
            Change
          </Button>
        </div>
      </div>
    )
  }

  return (
    <div className="space-y-2">
      <label htmlFor={inputId} className={labelClass}>
        {label}
      </label>
      <div className="flex flex-wrap items-center gap-2">
        <input
          ref={input}
          id={inputId}
          type="search"
          className={`${inputClass} min-w-0 flex-1`}
          value={search}
          maxLength={100}
          disabled={disabled}
          placeholder="Name or email"
          autoComplete="off"
          spellCheck={false}
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? errorId : undefined}
          onChange={(e) => {
            setSearch(e.target.value)
            setFound(null)
          }}
          onKeyDown={(e) => {
            if (e.key !== 'Enter') return
            e.preventDefault()
            find()
          }}
        />
        <Button size="sm" disabled={disabled || busy} onClick={find}>
          {busy ? 'Searching…' : 'Find'}
        </Button>
      </div>
      {error && (
        <p id={errorId} role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
      {found && (
        <div className="space-y-1">
          <p role="status" className="text-xs text-ink-soft">
            {found.length === 0
              ? 'No account matches. Someone without an account needs an invitation.'
              : found.length === MAX_ACCOUNTS_FOUND
                ? `The first ${MAX_ACCOUNTS_FOUND} are shown. Type more of the name to narrow them down.`
                : `${found.length} found.`}
          </p>
          {found.length > 0 && (
            <ul className="max-h-60 divide-y divide-line overflow-y-auto rounded-lg border border-line">
              {found.map((account) => (
                <li key={account.id}>
                  <button
                    type="button"
                    disabled={disabled || (openOnly && !account.isOpen)}
                    className="flex w-full flex-wrap items-baseline justify-between gap-x-3 px-3 py-2 text-left text-sm hover:bg-surface-muted disabled:cursor-not-allowed disabled:opacity-60"
                    onClick={() => choose({ id: account.id, name: account.name, email: account.email })}
                  >
                    <span className="min-w-0">
                      <span className="font-medium text-ink">{nameOf(account)}</span>
                      {account.name && <span className="block break-all text-xs text-ink-soft">{account.email}</span>}
                    </span>
                    {!account.isOpen && <span className="text-xs text-ink-soft">Account closed</span>}
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  )
}
