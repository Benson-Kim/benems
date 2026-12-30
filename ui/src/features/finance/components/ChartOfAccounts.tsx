import { useId, useState, type SubmitEvent } from 'react'
import { Plus } from 'lucide-react'
import { named } from '@/components/programme/cells'
import { Button } from '@/components/ui/Button'
import { Select } from '@/components/ui/Select'
import { StatusPill } from '@/components/ui/StatusPill'
import { Table, type Column } from '@/components/ui/Table'
import { inputClass } from '@/lib/formStyles'
import type { AccountInput, LedgerAccount } from '../api/ledgerTypes'
import { useAccountMutations, useAccounts, useLedgerAccess, type AccountMutations } from '../hooks/useLedger'
import { wordsOf } from '../model/enums'
import {
  accountCategories,
  functionalExpenseClasses,
  ledgerCurrencies,
  netAssetClasses,
  type AccountCategory,
  type FunctionalExpenseClass,
  type LedgerCurrency,
  type NetAssetClass,
} from '../model/ledger'
import type { Confirmation } from '../model/viewModels'
import { ErrorNote, Field, FormPanel, LoadFailure, QuietNote } from './parts'
import { stepsColumn } from './stepsColumn'
import { useQuestion } from './useQuestion'

const CODE = /^\d{4}(-[A-Z0-9]+)?$/
const MAX_CODE = 24
const MAX_NAME = 150

const confirmTurn = (a: LedgerAccount): Confirmation =>
  a.is_posting_allowed
    ? { title: `Close ${a.code} to entries?`, consequence: `Nothing new can be posted to ${a.name}. What is on it stays.`, confirm: 'Close to entries' }
    : { title: `Open ${a.code} to entries?`, consequence: `Vouchers can be posted to ${a.name} again.`, confirm: 'Open to entries' }

const kindOf = (a: LedgerAccount) => {
  const purpose = a.functional_expense_class === 'NOT_APPLICABLE' ? a.net_asset_class : a.functional_expense_class
  return named(wordsOf(a.account_type), purpose === 'NOT_APPLICABLE' ? '' : wordsOf(purpose))
}

const pillOf = (a: LedgerAccount) => {
  if (a.is_system_control) return <StatusPill label="Follows the fund pools" />
  return a.is_posting_allowed ? <StatusPill label="Takes entries" tone="bg-success/10 text-success" /> : <StatusPill label="Takes no entries" />
}

const stateOf = (a: LedgerAccount) => (
  <span className="block space-y-1">
    {pillOf(a)}
    {a.posting_refusal && <span className="block text-xs text-ink-soft">{a.posting_refusal}</span>}
  </span>
)

/** The accounts everything is counted on. */
export function ChartOfAccounts() {
  const { canKeep } = useLedgerAccess()
  const accounts = useAccounts()
  const mutations = useAccountMutations()
  const question = useQuestion(mutations.form)
  const [open, setOpen] = useState<{ account: LedgerAccount | null } | null>(null)
  const rows = accounts.data?.items ?? []

  const start = (account: LedgerAccount | null) => () => {
    mutations.form.clear()
    question.say(null)
    setOpen({ account })
  }

  const columns: Column<LedgerAccount>[] = [
    { header: 'Account', accessor: (a) => named(a.name, a.code) },
    { header: 'Kind', accessor: kindOf },
    { header: 'Currency', accessor: (a) => a.currency_lock ?? 'Any' },
    { header: 'Entries', accessor: stateOf },
    ...stepsColumn(
      rows,
      (a) => [
        canKeep && { label: 'Rename', run: start(a) },
        canKeep &&
          a.posting_refusal === null && {
            label: a.is_posting_allowed ? 'Close' : 'Open',
            run: question.ask(
              confirmTurn(a),
              (_, saved) => mutations.update(a, { is_posting_allowed: !a.is_posting_allowed }, saved),
              `${a.code} is ${a.is_posting_allowed ? 'closed' : 'open'} to entries.`,
            ),
          },
      ],
      mutations.form.busy,
    ),
  ]

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <QuietNote>An account keeps its code and kind for good, so older reports still mean the same.</QuietNote>
        {canKeep && (
          <Button onClick={start(null)}>
            <Plus className="size-4" aria-hidden="true" />
            Account
          </Button>
        )}
      </div>
      {question.note}
      {accounts.isError && !accounts.data ? (
        <LoadFailure message={accounts.error.message || 'The accounts could not be loaded.'} retry={() => accounts.refetch()} busy={accounts.isFetching} />
      ) : (
        <Table columns={columns} rows={rows} rowKey={(a) => a.id} loading={accounts.isPending} emptyMessage="No accounts." />
      )}
      {open && (
        <AccountForm
          key={open.account?.id ?? 'new'}
          account={open.account}
          mutations={mutations}
          onClose={() => setOpen(null)}
          onSaved={() => {
            setOpen(null)
            question.say('The account is saved.')
          }}
        />
      )}
      {/* The open form shows the identity check itself, so only one copy of it is on the page. */}
      {open === null && question.dialog}
    </div>
  )
}

interface FormProps {
  account: LedgerAccount | null
  mutations: AccountMutations
  onClose: () => void
  onSaved: () => void
}

const restricted = (kind: AccountCategory) => kind === 'NET_ASSETS' || kind === 'REVENUE'

export function AccountForm({ account, mutations, onClose, onSaved }: Readonly<FormProps>) {
  const formId = useId()
  const { form, create, update } = mutations
  const [code, setCode] = useState(account?.code ?? '')
  const [name, setName] = useState(account?.name ?? '')
  const [kind, setKind] = useState<AccountCategory>('EXPENSE')
  const [purpose, setPurpose] = useState<FunctionalExpenseClass>('PROGRAMME_SERVICES')
  const [restriction, setRestriction] = useState<NetAssetClass>('WITHOUT_DONOR_RESTRICTIONS')
  const [currency, setCurrency] = useState<LedgerCurrency | ''>('')

  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (form.busy || form.isOutdated) return
    if (!name.trim()) return form.refuse('Give the account a name.')
    if (account) return name.trim() === account.name ? onClose() : update(account, { name: name.trim() }, onSaved)
    if (!CODE.test(code.trim())) return form.refuse('Use four digits for the code, and a dash with letters when it needs one, such as 5830 or 1040-KES.')
    const input: AccountInput = {
      code: code.trim(),
      name: name.trim(),
      account_type: kind,
      functional_expense_class: kind === 'EXPENSE' ? purpose : 'NOT_APPLICABLE',
      net_asset_class: restricted(kind) ? restriction : 'NOT_APPLICABLE',
      currency_lock: currency || null,
    }
    create(input, onSaved)
  }

  return (
    <FormPanel id={formId} title={account ? `Rename ${account.code}` : 'New account'} submitLabel="Save" form={form} blocked={form.isOutdated} onClose={onClose}>
      <form id={formId} noValidate onSubmit={submit} className="space-y-4">
        <ErrorNote message={form.error} />
        <fieldset disabled={form.busy} className="space-y-4">
          {!account && (
            <Field label="Code" hint="Four digits, such as 5830. It never changes.">
              <input className={inputClass} value={code} maxLength={MAX_CODE} onChange={(e) => setCode(e.target.value.toUpperCase())} autoFocus />
            </Field>
          )}
          <Field label="Name" hint="Never name a student or graduate.">
            <input className={inputClass} value={name} maxLength={MAX_NAME} onChange={(e) => setName(e.target.value)} />
          </Field>
          {!account && (
            <>
              <Field label="Kind">
                <Select value={kind} onChange={(value) => setKind(value as AccountCategory)}>
                  {accountCategories.map((one) => (
                    <option key={one} value={one}>
                      {wordsOf(one)}
                    </option>
                  ))}
                </Select>
              </Field>
              {kind === 'EXPENSE' && (
                <Field label="What it is spent on">
                  <Select value={purpose} onChange={(value) => setPurpose(value as FunctionalExpenseClass)}>
                    {functionalExpenseClasses.map((one) => (
                      <option key={one} value={one}>
                        {wordsOf(one)}
                      </option>
                    ))}
                  </Select>
                </Field>
              )}
              {restricted(kind) && (
                <Field label="Donor restrictions">
                  <Select value={restriction} onChange={(value) => setRestriction(value as NetAssetClass)}>
                    {netAssetClasses.map((one) => (
                      <option key={one} value={one}>
                        {wordsOf(one)}
                      </option>
                    ))}
                  </Select>
                </Field>
              )}
              <Field label="Currency">
                <Select value={currency} onChange={(value) => setCurrency(value as LedgerCurrency | '')}>
                  <option value="">Any currency</option>
                  {ledgerCurrencies.map((one) => (
                    <option key={one} value={one}>
                      {one} only
                    </option>
                  ))}
                </Select>
              </Field>
            </>
          )}
        </fieldset>
      </form>
    </FormPanel>
  )
}
