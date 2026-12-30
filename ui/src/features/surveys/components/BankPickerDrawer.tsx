import { useState } from 'react'
import { Button } from '@/components/ui/Button'
import { SidePanel } from '@/components/ui/SidePanel'
import type { Question, QuestionKind } from '../api/types'
import { useBankItems } from '../hooks/queries'
import { kindLabels } from '../model/enums'
import { BANK_WORDS, failureOf } from '../model/errors'
import { KindFilter } from './KindFilter'
import { LoadFailure, LoadMore } from './parts'

interface Props {
  isFull: boolean
  onClose: () => void
  onPick: (question: Question) => void
}

export function BankPickerDrawer({ isFull, onClose, onPick }: Readonly<Props>) {
  const [kind, setKind] = useState<QuestionKind | ''>('')
  const [added, setAdded] = useState<string[]>([])
  const { list, rows } = useBankItems({ kind, archived: false })
  return (
    <SidePanel open onClose={onClose} title="Add from the question bank" subtitle="The survey gets its own copy, so later changes in the bank do not reach it." footer={<Button onClick={onClose}>Done</Button>}>
      <div className="space-y-4">
        <KindFilter value={kind} onChange={setKind} />
        {list.isPending && <p className="text-sm text-ink-soft">Loading…</p>}
        {list.isError && !list.isFetchNextPageError && <LoadFailure message={failureOf(list.error, 'The question bank could not be loaded. Try again shortly.', BANK_WORDS).message} retry={list.refetch} busy={list.isFetching} />}
        {list.isSuccess && !rows.length && <p className="text-sm text-ink-soft">No questions here yet.</p>}
        <ul className="divide-y divide-line">
          {rows.map((item) => (
            <li key={item.id} className="flex items-start justify-between gap-3 py-3">
              <div className="min-w-0 space-y-0.5">
                <p className="text-sm font-medium wrap-break-word text-ink">{item.question.label}</p>
                <p className="text-xs text-ink-soft">
                  {item.name}, {kindLabels[item.kind].toLowerCase()}
                </p>
              </div>
              <Button
                size="sm"
                disabled={isFull}
                aria-label={`Add “${item.name}”`}
                onClick={() => {
                  onPick({ ...item.question, bank_version_id: item.latest_version_id })
                  setAdded((names) => [...names, item.id])
                }}
              >
                {added.includes(item.id) ? 'Add again' : 'Add'}
              </Button>
            </li>
          ))}
        </ul>
        <LoadMore list={list} what="questions" />
      </div>
    </SidePanel>
  )
}
