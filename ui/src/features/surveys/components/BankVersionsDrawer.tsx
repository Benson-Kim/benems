import { SidePanel } from '@/components/ui/SidePanel'
import { formatDate } from '@/lib/dates'
import type { BankItem } from '../api/types'
import { useBankVersions } from '../hooks/queries'
import { BANK_WORDS, failureOf } from '../model/errors'
import { LoadFailure, LoadMore } from './parts'

export function BankVersionsDrawer({ item, onClose }: Readonly<{ item: BankItem; onClose: () => void }>) {
  const { list, rows } = useBankVersions(item.id)
  return (
    <SidePanel open onClose={onClose} title={item.name} subtitle="Every wording is kept, so older surveys can always be read as they were asked.">
      <div className="space-y-4">
        {list.isPending && <p className="text-sm text-ink-soft">Loading…</p>}
        {list.isError && !list.isFetchNextPageError && <LoadFailure message={failureOf(list.error, 'The versions could not be loaded. Try again shortly.', BANK_WORDS).message} retry={list.refetch} busy={list.isFetching} />}
        <ol className="divide-y divide-line">
          {rows.map((version) => (
            <li key={version.id} className="space-y-1 py-3">
              <p className="text-xs text-ink-soft">
                Version {version.number}, {formatDate(version.created_at)}
              </p>
              <p className="text-sm wrap-break-word whitespace-pre-wrap text-ink">{version.question.label}</p>
              {'options' in version.question && <p className="text-xs text-ink-soft">{version.question.options.map(({ label }) => label).join(' · ')}</p>}
            </li>
          ))}
        </ol>
        <LoadMore list={list} what="versions" />
      </div>
    </SidePanel>
  )
}
