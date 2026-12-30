import { useState } from 'react'
import { Share2 } from 'lucide-react'
import { ConfirmActionDialog } from '@/components/records/ConfirmActionDialog'
import { FormDrawer } from '@/components/records/FormDrawer'
import { Loaded } from '@/components/records/Loaded'
import { Field, LoadMore, TextField } from '@/components/records/parts'
import { Button } from '@/components/ui/Button'
import { Select } from '@/components/ui/Select'
import { StatusPill } from '@/components/ui/StatusPill'
import { formatDate, orgTodayIso } from '@/lib/dates'
import type { Confirmation } from '@/lib/records/types'
import type { CollaborationLink, OwnWorkspace } from '../api/types'
import { useLinkMutations, type LinkStep } from '../hooks/useWorkspaceMutations'
import { useLinks, useMotions } from '../hooks/queries'
import { useSeat } from '../hooks/useSeat'
import { linkProblem, MAX_CODE, MAX_LINK_DAYS, MAX_NOTE } from '../model/validation'
import { linkTone, wordsOf } from '../model/words'
import { MotionCard } from './MotionCard'
import { Card, SectionHeading } from './parts'
import { VisitCard } from './VisitCard'

const DEFAULT_DAYS = '30'

function ShareDrawer({ workspaceId, onClose }: Readonly<{ workspaceId: string; onClose: () => void }>) {
  const { form, propose } = useLinkMutations()
  const { list, rows } = useMotions(workspaceId)
  const [motionId, setMotionId] = useState('')
  const [code, setCode] = useState('')
  const [purpose, setPurpose] = useState('')
  const [days, setDays] = useState(DEFAULT_DAYS)
  const own = rows.filter((motion) => !motion.is_shared)

  const submit = () => {
    const input = {
      source_committee_id: workspaceId,
      target_code: code.trim().toUpperCase(),
      link_type: 'resource' as const,
      resource_type: 'committee_motion' as const,
      resource_id: motionId,
      purpose: purpose.trim(),
      days: Number(days),
    }
    const problem = linkProblem(input)
    if (problem) return form.refuse(problem)
    propose(input, onClose)
  }
  return (
    <FormDrawer
      title="Share a motion"
      subtitle="Someone else who leads this committee must approve it, and the other committee must accept it, before anything is shown."
      submitLabel="Propose"
      form={form}
      onSubmit={submit}
      onClose={onClose}
    >
      <Field label="Motion">
        <Select value={motionId} onChange={setMotionId}>
          <option value="">{list.isPending ? 'Loading…' : 'Choose a motion'}</option>
          {own.map((motion) => (
            <option key={motion.id} value={motion.id}>
              {motion.title}
            </option>
          ))}
        </Select>
      </Field>
      <LoadMore list={list} what="motions" />
      <TextField label="Code of the other committee" value={code} maxLength={MAX_CODE} onChange={setCode} />
      <TextField label="Why they need it" value={purpose} maxLength={MAX_NOTE} onChange={setPurpose} />
      <TextField label={`Days to share it for (at most ${MAX_LINK_DAYS})`} value={days} maxLength={3} onChange={setDays} />
    </FormDrawer>
  )
}

const asks: Record<LinkStep, Confirmation> = {
  approve: { title: 'Approve sharing this?', consequence: 'The other committee is asked to accept it. They see it only once they do.', confirm: 'Approve' },
  accept: { title: 'Accept this?', consequence: 'Everyone on your committee can read it until it ends. It cannot be passed on to another committee.', confirm: 'Accept' },
  revoke: {
    title: 'Stop sharing this?',
    consequence: 'It closes to the other committee at once. Sharing it again needs a new proposal.',
    confirm: 'Stop sharing',
    permanent: true,
    needsReason: true,
  },
}

interface LinkProps {
  link: CollaborationLink
  workspaceId: string
  accountId: string
  leads: boolean
}

function LinkCard({ link, workspaceId, accountId, leads }: Readonly<LinkProps>) {
  const { form, decide } = useLinkMutations()
  const [step, setStep] = useState<LinkStep | null>(null)
  const isSource = link.source_committee_id === workspaceId
  const isTarget = link.target_committee_id === workspaceId
  const isOpen = link.status !== 'revoked' && link.status !== 'expired'
  const stop = () => {
    form.clear()
    setStep(null)
  }
  return (
    <Card>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <h3 className="wrap-break-word text-sm font-semibold text-ink">
          {link.source_name} to {link.target_name}
        </h3>
        <StatusPill label={wordsOf(link.status)} tone={linkTone[link.status]} />
      </div>
      <p className="wrap-break-word text-sm text-ink">{link.purpose}</p>
      <p className="text-xs text-ink-soft">
        {link.resource_type ? wordsOf(link.resource_type) : 'Working together'}, until {formatDate(link.expires_at)}
        {link.revoked_at && `. Stopped ${formatDate(link.revoked_at)}`}
        {link.revocation_reason && `: ${link.revocation_reason}`}
        {link.status === 'expired' && link.expires_at.slice(0, 10) > orgTodayIso() && `. ${link.source_name} has been archived`}
      </p>
      {link.motion && <MotionCard motion={link.motion} />}
      {link.window && <VisitCard visit={link.window} />}
      {leads && isOpen && (
        <div className="flex flex-wrap gap-2">
          {isSource && link.status === 'proposed' && link.proposed_by_id !== accountId && (
            <Button size="sm" variant="primary" onClick={() => setStep('approve')}>
              Approve
            </Button>
          )}
          {isTarget && link.status === 'source_approved' && (
            <Button size="sm" variant="primary" onClick={() => setStep('accept')}>
              Accept
            </Button>
          )}
          {(isSource || isTarget) && (
            <Button size="sm" onClick={() => setStep('revoke')}>
              Stop sharing
            </Button>
          )}
        </div>
      )}
      <ConfirmActionDialog asking={step && asks[step]} form={form} onConfirm={(reason) => step && decide(link, step, reason, stop)} onClose={stop} />
      {form.modal}
    </Card>
  )
}

export function CollaborationsPage({ workspace }: Readonly<{ workspace: OwnWorkspace }>) {
  const { list, rows } = useLinks()
  const { accountId, leads, takesPart } = useSeat(workspace)
  const [isSharing, setIsSharing] = useState(false)
  return (
    <section className="space-y-4">
      <SectionHeading title="Shared with other committees">
        {takesPart && (
          <Button size="sm" variant="primary" onClick={() => setIsSharing(true)}>
            <Share2 className="size-4" aria-hidden="true" />
            Share a motion
          </Button>
        )}
      </SectionHeading>
      <Loaded query={list} what="What is shared">
        {() =>
          rows.length === 0 ? (
            <p className="text-sm text-ink-soft">Nothing is shared with or by this committee.</p>
          ) : (
            <div className="space-y-3">
              {rows.map((link) => (
                <LinkCard key={link.id} link={link} workspaceId={workspace.workspace_id} accountId={accountId} leads={leads} />
              ))}
              <LoadMore list={list} what="shared records" />
            </div>
          )
        }
      </Loaded>
      {isSharing && <ShareDrawer workspaceId={workspace.workspace_id} onClose={() => setIsSharing(false)} />}
    </section>
  )
}
