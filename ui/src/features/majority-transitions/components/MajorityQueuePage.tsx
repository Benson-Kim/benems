import { useState } from 'react'
import { FormDrawer } from '@/components/records/FormDrawer'
import { Loaded } from '@/components/records/Loaded'
import { PageHeading } from '@/components/records/PageHeading'
import { ErrorNote, Field, LoadMore, TextField } from '@/components/records/parts'
import { DateField } from '@/components/ui/DateField'
import { FilterSelect } from '@/components/ui/FilterSelect'
import { RowAction } from '@/components/ui/RecordActions'
import { StatusPill } from '@/components/ui/StatusPill'
import { Table, type Column } from '@/components/ui/Table'
import { TextArea } from '@/components/ui/TextArea'
import { formatDate } from '@/lib/dates'
import { can } from '@/lib/permissions'
import { MAX_REASON } from '@/lib/records/reasons'
import { useSignedInUser } from '@/lib/session'
import type { MajorityCase } from '../api/types'
import { useMajorityCases, useMajorityMutations } from '../hooks/useMajority'
import { inviteProblem, MAX_EMAIL, MAX_REFERENCE, mayInvite, verifyInput, verifyProblem } from '../model/rules'
import { MAJORITY_STATUSES, statusTone, statusWords, type MajorityStatus } from '../model/words'

interface DrawerProps {
  row: MajorityCase
  /** Set once the person has moved past this step. */
  closed: string | null
  onClose: () => void
}

const CHECK = 'Check it against an official document. Someone else then opens their portal.'
const CHECK_FOR_ADMIN =
  'Check it against an official document. Another system admin must then open their portal, because you cannot do both. If you are the only system admin, ask a records steward to confirm this instead.'

function VerifyDrawer({ row, closed, canInvite, onClose }: Readonly<DrawerProps & { canInvite: boolean }>) {
  const { form, verify } = useMajorityMutations()
  const [reference, setReference] = useState('')
  const [birthDate, setBirthDate] = useState(row.date_of_birth ?? '')
  const [birthYear, setBirthYear] = useState(row.birth_year?.toString() ?? '')
  const [note, setNote] = useState('')
  const submit = () => {
    const input = verifyInput(reference, birthDate, birthYear, note)
    const problem = verifyProblem(input)
    if (problem) return form.refuse(problem)
    verify(row, input, onClose)
  }
  return (
    <FormDrawer
      title={`Confirm the birth date of ${row.full_name}`}
      subtitle={canInvite ? CHECK_FOR_ADMIN : CHECK}
      submitLabel="Confirm"
      form={form}
      closed={form.busy ? null : closed}
      onSubmit={submit}
      onClose={onClose}
    >
      <TextField label="Where the document is kept" value={reference} maxLength={MAX_REFERENCE} placeholder="For example, file 12 in the records office" onChange={setReference} />
      <Field label="Birth date">
        <DateField value={birthDate} onChange={setBirthDate} />
      </Field>
      {!birthDate && <TextField label="Birth year, if the document shows no exact date" value={birthYear} maxLength={4} onChange={setBirthYear} />}
      <Field label="Note (optional)">
        <TextArea rows={3} maxLength={MAX_REASON} value={note} onChange={(e) => setNote(e.target.value)} />
      </Field>
    </FormDrawer>
  )
}

function InviteDrawer({ row, closed, onClose }: Readonly<DrawerProps>) {
  const { form, invite } = useMajorityMutations()
  const [email, setEmail] = useState('')
  const [reason, setReason] = useState('')
  const submit = () => {
    const input = { ...(!row.has_account && { email: email.trim() }), reason: reason.trim() }
    const problem = inviteProblem(input)
    if (problem) return form.refuse(problem)
    invite(row, input, onClose)
  }
  return (
    <FormDrawer
      title={`Open the portal for ${row.full_name}`}
      subtitle={`${row.has_account ? 'They already have an account, so they are asked the next time they open the portal. ' : ''}Once they agree, their record opens to them and closes to their guardians.`}
      submitLabel={row.has_account ? 'Ask for consent' : 'Send invitation'}
      form={form}
      closed={form.busy ? null : closed}
      onSubmit={submit}
      onClose={onClose}
    >
      {!row.has_account && <TextField label="Their own email address" value={email} maxLength={MAX_EMAIL} onChange={setEmail} />}
      <Field label="Reason">
        <TextArea rows={3} maxLength={MAX_REASON} value={reason} onChange={(e) => setReason(e.target.value)} />
      </Field>
    </FormDrawer>
  )
}

const birthOf = (row: MajorityCase) => {
  if (row.date_of_birth) return formatDate(row.date_of_birth)
  return row.birth_year ? String(row.birth_year) : 'Not recorded'
}

const columns: Column<MajorityCase>[] = [
  { header: 'Name', accessor: (row) => row.full_name, sortValue: (row) => row.full_name },
  { header: 'Code', accessor: (row) => row.kh_code, sortValue: (row) => row.kh_code },
  { header: 'School', accessor: (row) => row.school_name, sortValue: (row) => row.school_name },
  { header: 'Born', accessor: birthOf },
  { header: 'Status', accessor: (row) => <StatusPill label={statusWords[row.status]} tone={statusTone[row.status]} />, sortValue: (row) => MAJORITY_STATUSES.indexOf(row.status) },
]

type Open = { kind: 'verify' | 'invite'; row: MajorityCase }

/** People turning 18, from confirming their birth date to their own answer. */
export function MajorityQueuePage() {
  const user = useSignedInUser()
  const [status, setStatus] = useState<MajorityStatus | 'all'>('all')
  const [open, setOpen] = useState<Open | null>(null)
  const [openedAt] = useState(() => Date.now())
  const { list, rows } = useMajorityCases(status === 'all' ? null : status)
  const canVerify = can(user, 'majority.verify')
  const canInvite = can(user, 'majority.invite')
  const actions: Column<MajorityCase> = {
    header: 'Actions',
    align: 'right',
    accessor: (row) => {
      if (canVerify && row.status === 'pending_verification') return <RowAction label="Confirm birth date" onClick={() => setOpen({ kind: 'verify', row })} />
      if (canInvite && mayInvite(row, user.accountId, openedAt)) return <RowAction label="Open portal" onClick={() => setOpen({ kind: 'invite', row })} />
      return null
    },
  }
  const close = () => setOpen(null)
  // The list is read again after a refusal, and the next try has to carry the version it shows
  const latest = open && rows.find(({ id }) => id === open.row.id)
  const stillOpen = open?.kind === 'verify' ? latest?.status === 'pending_verification' : latest && mayInvite(latest, user.accountId, openedAt)
  const drawer = { closed: stillOpen ? null : 'Someone else has already done this step.', onClose: close }
  return (
    <div className="space-y-6">
      <PageHeading title="New adults">
        At 18, people take over their own record. Until every step here is done they are treated as a child, and their guardians keep access.
      </PageHeading>
      <FilterSelect
        label="Status"
        allLabel="Every status"
        value={status}
        options={MAJORITY_STATUSES}
        optionLabel={(one) => statusWords[one]}
        onChange={setStatus}
        className="block max-w-60"
      />
      {list.isFetchNextPageError && <ErrorNote message="More people could not be loaded. Try again." />}
      <Loaded query={list} what="The list">
        {() => (
          <>
            <Table columns={canVerify || canInvite ? [...columns, actions] : columns} rows={rows} rowKey={(row) => row.id} emptyMessage="Nobody is waiting." />
            <LoadMore list={list} what="people" />
          </>
        )}
      </Loaded>
      {open?.kind === 'verify' && <VerifyDrawer {...drawer} row={latest ?? open.row} canInvite={canInvite} />}
      {open?.kind === 'invite' && <InviteDrawer {...drawer} row={latest ?? open.row} />}
    </div>
  )
}
