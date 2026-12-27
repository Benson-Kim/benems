import { FilterSelect } from '@/components/ui/FilterSelect'
import { kindLabels, QUESTION_KINDS } from '../model/enums'
import type { QuestionKind } from '../api/types'

export function KindFilter({ value, onChange }: Readonly<{ value: QuestionKind | ''; onChange: (kind: QuestionKind | '') => void }>) {
  return (
    <FilterSelect
      label="Kind"
      allLabel="All kinds"
      value={value || 'all'}
      options={QUESTION_KINDS}
      optionLabel={(kind) => kindLabels[kind]}
      onChange={(kind) => onChange(kind === 'all' ? '' : kind)}
      className="md:w-52"
    />
  )
}
