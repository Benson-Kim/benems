import { useState } from 'react'
import { ConfirmActionDialog } from '@/components/records/ConfirmActionDialog'
import { FormDrawer } from '@/components/records/FormDrawer'
import { Card, Fact } from '@/components/records/layout'
import { Loaded } from '@/components/records/Loaded'
import { PageHeading } from '@/components/records/PageHeading'
import { Field, LoadMore, TextField } from '@/components/records/parts'
import { Button } from '@/components/ui/Button'
import { StatusPill } from '@/components/ui/StatusPill'
import { TextArea } from '@/components/ui/TextArea'
import { can } from '@/lib/permissions'
import type { Confirmation } from '@/lib/records/types'
import { useSignedInUser } from '@/lib/session'
import type { SponsorshipPolicy } from '../api/types'
import { usePolicies } from '../hooks/queries'
import { usePolicyMutations } from '../hooks/useDonorMutations'
import { MAX_CODE, MAX_NAME, MAX_REFERENCE, MAX_TEXT, policyProblem } from '../model/validation'
import { policyBadge, SHARE_FIELDS, shareFieldWords, type ShareField } from '../model/words'
import { ShareFields } from './ShareFields'

type Decision = 'approve' | 'end'

const QUESTIONS: Record<Decision, Confirmation> = {
  approve: {
    title: 'Approve this policy?',
    consequence: 'It can then be used for a donor. Only adults who agree themselves can ever be shown under it.',
    confirm: 'Approve policy',
  },
  end: {
    title: 'End this policy?',
    consequence: 'Every card under it closes to its donor at once. It cannot be used again.',
    confirm: 'End policy',
    permanent: true,
  },
}

function PolicyDrawer({ onClose }: Readonly<{ onClose: () => void }>) {
  const { form, propose } = usePolicyMutations()
  const [code, setCode] = useState('')
  const [label, setLabel] = useState('')
  const [reference, setReference] = useState('')
  const [basis, setBasis] = useState('')
  const [fields, setFields] = useState<ShareField[]>([])
  const submit = () => {
    const input = { code: code.trim(), label: label.trim(), dpia_reference_code: reference.trim(), legal_basis_summary: basis.trim(), allowed_fields: fields }
    const problem = policyProblem(input)
    if (problem) return form.refuse(problem)
    propose(input, onClose)
  }
  return (
    <FormDrawer title="Propose a policy" subtitle="Another custodian has to approve it before any donor can use it." submitLabel="Propose" form={form} onSubmit={submit} onClose={onClose}>
      <TextField label="Code" value={code} maxLength={MAX_CODE} onChange={(value) => setCode(value.toUpperCase())} />
      <TextField label="Name" value={label} maxLength={MAX_NAME} onChange={setLabel} />
      <TextField label="Data protection assessment reference" value={reference} maxLength={MAX_REFERENCE} onChange={setReference} />
      <Field label="What allows this, in words an adult reads before agreeing">
        <TextArea rows={5} maxLength={MAX_TEXT} value={basis} onChange={(e) => setBasis(e.target.value)} />
      </Field>
      <ShareFields legend="What a card may hold" allowed={SHARE_FIELDS} chosen={fields} onChange={setFields} />
    </FormDrawer>
  )
}

function PolicyCard({ policy }: Readonly<{ policy: SponsorshipPolicy }>) {
  const user = useSignedInUser()
  const { form, decide } = usePolicyMutations()
  const [asking, setAsking] = useState<Decision | null>(null)
  const isOwn = policy.proposed_by_id === user.accountId
  const isProposed = policy.status === 'proposed'
  const close = () => {
    form.clear()
    setAsking(null)
  }
  return (
    <Card>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="wrap-break-word font-semibold text-ink">
          {policy.label} ({policy.code})
        </h2>
        <StatusPill {...policyBadge[policy.status]} />
      </div>
      <dl className="grid gap-4 sm:grid-cols-2">
        <Fact label="Assessment">{policy.dpia_reference_code}</Fact>
        <Fact label="A card may hold">{policy.allowed_fields.map((field) => shareFieldWords[field]).join('; ')}</Fact>
      </dl>
      <p className="wrap-break-word whitespace-pre-line text-sm text-ink">{policy.legal_basis_summary}</p>
      {policy.status !== 'ended' && (
        <div className="flex flex-wrap items-center gap-2">
          {isProposed && !isOwn && can(user, 'sponsorship.approvePolicy') && (
            <Button size="sm" variant="primary" onClick={() => setAsking('approve')}>
              Approve
            </Button>
          )}
          {can(user, 'sponsorship.proposePolicy') && (
            <Button size="sm" onClick={() => setAsking('end')}>
              End policy
            </Button>
          )}
          {isProposed && isOwn && <p className="text-xs text-ink-soft">Another custodian has to approve the policy you proposed.</p>}
        </div>
      )}
      <ConfirmActionDialog asking={asking && QUESTIONS[asking]} form={form} onConfirm={() => asking && decide(policy.id, asking, close)} onClose={close} />
      {form.modal}
    </Card>
  )
}

export function SponsorshipPoliciesPage() {
  const user = useSignedInUser()
  const { list, rows } = usePolicies()
  const [isAdding, setIsAdding] = useState(false)
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <PageHeading title="Sponsorship policies">The rules under which an adult may let a donor read about them. Nobody under 18 can ever be shown.</PageHeading>
        {can(user, 'sponsorship.proposePolicy') && (
          <Button variant="primary" onClick={() => setIsAdding(true)}>
            Propose a policy
          </Button>
        )}
      </div>
      <Loaded query={list} what="The policies">
        {() => (
          <div className="space-y-4">
            {rows.length === 0 && <p className="text-sm text-ink-soft">No policy has been proposed. Until one is approved, no donor reads about anyone.</p>}
            {rows.map((one) => (
              <PolicyCard key={one.id} policy={one} />
            ))}
            <LoadMore list={list} what="policies" />
          </div>
        )}
      </Loaded>
      {isAdding && <PolicyDrawer onClose={() => setIsAdding(false)} />}
    </div>
  )
}
