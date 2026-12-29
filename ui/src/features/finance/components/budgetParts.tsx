import { Select } from '@/components/ui/Select'
import { Field, LoadFailure } from '@/components/records/parts'
import { formatDate } from '@/lib/dates'
import type { Currency } from '@/lib/money'
import { useUnusedMotions } from '../hooks/useCommitteeBudgets'
import { waterfallOf, waterfallText, type LineFigures, type WaterfallPart } from '../model/budgetGovernance'
import { Money, QuietNote } from './parts'

const partTone: Record<WaterfallPart['key'], string> = {
  disbursed: 'bg-ink-soft',
  encumbered: 'bg-warning',
  headroom: 'bg-success/40',
}

type Figures = Pick<LineFigures, 'approved_minor' | 'variance_override_minor' | 'encumbered_minor' | 'disbursed_minor'>

/** What is paid, what is reserved and what is left of a ceiling. The words below it carry the same figures. */
export function HeadroomBar({ figures, currency }: Readonly<{ figures: Figures; currency: Currency }>) {
  const parts = waterfallOf(figures)
  return (
    <div className="space-y-1.5">
      <div role="img" aria-label={waterfallText(parts, currency)} className="flex h-2.5 gap-0.5 overflow-hidden rounded-full bg-surface-muted">
        {parts.map(({ key, minor, percent }) => minor > 0 && <span key={key} className={partTone[key]} style={{ width: `${percent}%` }} />)}
      </div>
      <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-ink-soft">
        {parts.map(({ key, label, minor }) => (
          <li key={key} className="flex items-center gap-1.5">
            <span aria-hidden="true" className={`size-2 rounded-full ${partTone[key]}`} />
            {label} <Money minor={minor} currency={currency} />
          </li>
        ))}
      </ul>
    </div>
  )
}

interface MotionPickerProps {
  workspaceId: string
  value: string
  /** What leaving it empty means. Without this a motion has to be chosen. */
  none?: string
  onChange: (motionId: string) => void
}

/** Only motions that can still be used are listed, because each one authorizes a single decision. */
export function MotionPicker({ workspaceId, value, none, onChange }: Readonly<MotionPickerProps>) {
  const motions = useUnusedMotions(workspaceId)
  if (motions.isError && !motions.data) return <LoadFailure message="The committee’s motions could not be loaded." retry={() => motions.refetch()} busy={motions.isFetching} />
  const rows = motions.data ?? []
  return (
    <div className="space-y-1.5">
      <Field label="Motion that authorizes this">
        <Select value={value} onChange={onChange}>
          <option value="">{motions.isPending ? 'Loading…' : (none ?? 'Choose a motion')}</option>
          {rows.map((motion) => (
            <option key={motion.id} value={motion.id}>
              {motion.title}
              {motion.adopted_at && `, adopted ${formatDate(motion.adopted_at)}`}
            </option>
          ))}
        </Select>
      </Field>
      <QuietNote>
        {!motions.isPending && rows.length === 0
          ? 'The committee has no adopted motion about money that is still unused. Put one to the vote under Motions first.'
          : 'A motion can authorize one decision. Once used here, it cannot be used again.'}
      </QuietNote>
    </div>
  )
}
