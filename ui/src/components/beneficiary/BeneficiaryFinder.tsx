import { useState } from 'react'
import { SearchInput } from '@/components/ui/SearchInput'
import { beneficiaryCode, type BeneficiaryStage, type BeneficiarySummary } from '@/lib/beneficiaryList'
import { UserFacingError } from '@/lib/errors'
import { useBeneficiarySearch } from '@/lib/useBeneficiarySearch'

/** Finds one beneficiary among everyone the server lets this person see. */
export function BeneficiaryFinder({
  label,
  stage,
  onPick,
}: Readonly<{ label: string; stage?: BeneficiaryStage; onPick: (beneficiary: BeneficiarySummary) => void }>) {
  const [text, setText] = useState('')
  const { matches, searching, error, asked } = useBeneficiarySearch(text, stage)
  return (
    <div className="space-y-2">
      <SearchInput label={label} value={text} onChange={setText} placeholder="Type a name or beneficiary ID" />
      <p role="status" className={`text-xs ${error ? 'text-danger' : 'text-ink-soft'}`}>
        {error
          ? error instanceof UserFacingError
            ? error.message
            : 'The search did not work. Try again.'
          : searching
            ? 'Searching…'
            : asked && matches.length === 0
              ? 'No matches.'
              : ''}
      </p>
      {matches.length > 0 && (
        <ul className="divide-y divide-line rounded-lg border border-line">
          {matches.map((b) => (
            <li key={b.id}>
              <button type="button" onClick={() => onPick(b)} className="block w-full px-3 py-2 text-left hover:bg-surface-muted">
                <span className="block text-sm font-medium text-ink">{b.name}</span>
                <span className="block text-xs text-ink-soft">
                  {beneficiaryCode(b)}, {b.school}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
