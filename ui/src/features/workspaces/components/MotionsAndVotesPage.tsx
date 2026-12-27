import { useState } from 'react'
import { Plus } from 'lucide-react'
import { ConfirmActionDialog } from '@/components/records/ConfirmActionDialog'
import { FormDrawer } from '@/components/records/FormDrawer'
import { Loaded } from '@/components/records/Loaded'
import { ErrorNote, Field, LoadMore, TextField } from '@/components/records/parts'
import { Button } from '@/components/ui/Button'
import { Select } from '@/components/ui/Select'
import { TextArea } from '@/components/ui/TextArea'
import type { Confirmation } from '@/lib/records/types'
import type { Motion, MotionInput, OwnWorkspace } from '../api/types'
import { useMotionMutations } from '../hooks/useWorkspaceMutations'
import { useMotions } from '../hooks/queries'
import { useSeat } from '../hooks/useSeat'
import { MAX_BODY, MAX_TITLE, motionProblem } from '../model/validation'
import { CHOICES, MOTION_CATEGORIES, THRESHOLDS, wordsOf, type Choice, type MotionCategory, type Threshold } from '../model/words'
import { MotionCard } from './MotionCard'
import { SectionHeading } from './parts'

function MotionDrawer({ workspaceId, onClose }: Readonly<{ workspaceId: string; onClose: () => void }>) {
  const { form, create } = useMotionMutations(workspaceId)
  const [draft, setDraft] = useState<MotionInput>({ title: '', body: '', category: 'general', threshold: 'simple' })
  const set = (change: Partial<MotionInput>) => setDraft((current) => ({ ...current, ...change }))
  const submit = () => {
    const problem = motionProblem(draft)
    if (problem) return form.refuse(problem)
    create({ ...draft, title: draft.title.trim(), body: draft.body.trim() }, onClose)
  }
  return (
    <FormDrawer title="Put a motion forward" subtitle="It cannot be reworded once people can vote on it." submitLabel="Put forward" form={form} onSubmit={submit} onClose={onClose}>
      <TextField label="What the committee should decide" value={draft.title} maxLength={MAX_TITLE} onChange={(title) => set({ title })} />
      <Field label="Details">
        <TextArea rows={6} maxLength={MAX_BODY} value={draft.body} onChange={(e) => set({ body: e.target.value })} />
      </Field>
      <Field label="About">
        <Select value={draft.category} onChange={(value) => set({ category: value as MotionCategory })}>
          {MOTION_CATEGORIES.map((one) => (
            <option key={one} value={one}>
              {wordsOf(one)}
            </option>
          ))}
        </Select>
      </Field>
      <Field label="Passes with">
        <Select value={draft.threshold} onChange={(value) => set({ threshold: value as Threshold })}>
          {THRESHOLDS.map((one) => (
            <option key={one} value={one}>
              {wordsOf(one)}
            </option>
          ))}
        </Select>
      </Field>
    </FormDrawer>
  )
}

type Step = { kind: 'vote'; choice: Choice } | { kind: 'aside' } | { kind: 'decide' } | { kind: 'withdraw' }

const asks: Record<Step['kind'], Confirmation> = {
  vote: { title: 'Cast this vote?', consequence: 'A vote cannot be changed or taken back.', confirm: 'Vote', permanent: true },
  aside: {
    title: 'Stand aside from this motion?',
    consequence: 'You cannot vote on it, close it or withdraw it, and a vote you already cast stops counting. This cannot be undone.',
    confirm: 'Stand aside',
    permanent: true,
    needsReason: true,
  },
  decide: { title: 'Close the vote?', consequence: 'The votes cast so far decide the motion, and nobody can vote on it again.', confirm: 'Close the vote', permanent: true },
  withdraw: { title: 'Withdraw this motion?', consequence: 'It ends without a decision, and nobody can vote on it again.', confirm: 'Withdraw', permanent: true },
}

const confirmationOf = (step: Step): Confirmation => (step.kind === 'vote' ? { ...asks.vote, title: `Vote “${wordsOf(step.choice)}”?` } : asks[step.kind])

function OpenMotion({ motion, seat }: Readonly<{ motion: Motion; seat: ReturnType<typeof useSeat> }>) {
  const { form, vote, close, standAside } = useMotionMutations(motion.workspace_id)
  const [step, setStep] = useState<Step | null>(null)
  const hasStoodAside = motion.recused_ids.includes(seat.accountId)
  const isOwn = motion.moved_by_id === seat.accountId
  const mayClose = seat.leads && !hasStoodAside
  const mayWithdraw = !hasStoodAside && (seat.leads || (seat.takesPart && isOwn))
  const stop = () => {
    form.clear()
    setStep(null)
  }
  const confirm = (reason: string) => {
    if (!step) return
    if (step.kind === 'vote') return vote(motion, step.choice, stop)
    if (step.kind === 'aside') return standAside(motion, reason, stop)
    close(motion, step.kind, stop)
  }
  return (
    <>
      {motion.own_choice && <p className="text-sm text-ink">You voted “{wordsOf(motion.own_choice)}”.</p>}
      {hasStoodAside && <p className="text-sm text-ink">You stood aside from this motion.</p>}
      <div className="flex flex-wrap gap-2">
        {seat.votes &&
          !motion.own_choice &&
          !hasStoodAside &&
          CHOICES.map((choice) => (
            <Button key={choice} size="sm" onClick={() => setStep({ kind: 'vote', choice })}>
              {wordsOf(choice)}
            </Button>
          ))}
        {seat.takesPart && !hasStoodAside && (
          <Button size="sm" onClick={() => setStep({ kind: 'aside' })}>
            Stand aside
          </Button>
        )}
        {mayClose && (
          <Button size="sm" variant="primary" onClick={() => setStep({ kind: 'decide' })}>
            Close the vote
          </Button>
        )}
        {mayWithdraw && (
          <Button size="sm" onClick={() => setStep({ kind: 'withdraw' })}>
            Withdraw
          </Button>
        )}
      </div>
      <ConfirmActionDialog asking={step && confirmationOf(step)} form={form} onConfirm={confirm} onClose={stop} />
      {form.modal}
    </>
  )
}

export function MotionsAndVotesPage({ workspace }: Readonly<{ workspace: OwnWorkspace }>) {
  const { list, rows } = useMotions(workspace.workspace_id)
  const seat = useSeat(workspace)
  const [isAdding, setIsAdding] = useState(false)
  return (
    <section className="space-y-4">
      <SectionHeading title="Motions and votes">
        {seat.votes && (
          <Button size="sm" variant="primary" onClick={() => setIsAdding(true)}>
            <Plus className="size-4" aria-hidden="true" />
            Put a motion forward
          </Button>
        )}
      </SectionHeading>
      {list.isFetchNextPageError && <ErrorNote message="More motions could not be loaded. Try again." />}
      <Loaded query={list} what="The motions">
        {() =>
          rows.length === 0 ? (
            <p className="text-sm text-ink-soft">No motions yet.</p>
          ) : (
            <div className="space-y-3">
              {rows.map((motion) => (
                <MotionCard key={motion.id} motion={motion}>
                  {motion.status === 'open' && <OpenMotion motion={motion} seat={seat} />}
                </MotionCard>
              ))}
              <LoadMore list={list} what="motions" />
            </div>
          )
        }
      </Loaded>
      {isAdding && <MotionDrawer workspaceId={workspace.workspace_id} onClose={() => setIsAdding(false)} />}
    </section>
  )
}
