import { useId, useState } from 'react'
import { isAccountId, type AccessAdminApi } from '@/lib/accessAdmin'
import type { Person } from '@/lib/accountPerson'
import { inputClass, labelClass } from '@/lib/formStyles'
import { actorHasOrgScope } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'
import { AccountPicker } from './AccountPicker'

interface Props {
  api: Pick<AccessAdminApi, 'findAccounts'>
  value: Person | null
  disabled: boolean
  onChange: (person: Person | null) => void
}

function AccountIdField({ value, disabled, onChange }: Readonly<Omit<Props, 'api'>>) {
  const id = useId()
  const [text, setText] = useState(value?.id ?? '')
  return (
    <div className="space-y-1">
      <label htmlFor={id} className={labelClass}>
        Account id
      </label>
      <input
        id={id}
        className={inputClass}
        value={text}
        maxLength={36}
        disabled={disabled}
        autoComplete="off"
        spellCheck={false}
        aria-describedby={`${id}-hint`}
        onChange={(e) => {
          const typed = e.target.value
          setText(typed)
          const accountId = typed.trim()
          onChange(isAccountId(accountId) ? { id: accountId, name: '', email: '' } : null)
        }}
      />
      <p id={`${id}-hint`} className="text-xs text-ink-soft">
        Only an administrator for the whole organization can search accounts by name. They find the account id on this page, once they have chosen the person.
      </p>
    </div>
  )
}

/** Who receives a role. Somebody who gives access in one place may not search every account, so they enter the id. */
export function GranteeField({ api, value, disabled, onChange }: Readonly<Props>) {
  const user = useSignedInUser()
  return actorHasOrgScope(user) ? (
    <AccountPicker api={api} label="Person" value={value} disabled={disabled} openOnly onChange={onChange} />
  ) : (
    <AccountIdField value={value} disabled={disabled} onChange={onChange} />
  )
}
