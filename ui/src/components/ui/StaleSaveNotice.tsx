import { EditedStamp } from '@/components/ui/EditedStamp'
import type { StoredRecord } from '@/lib/mockStore'
import { changedFields, type FieldDisplay, type FieldLabels } from '@/lib/staleSave'
import { Button } from '@/components/ui/Button'

interface StaleSaveNoticeProps<T extends StoredRecord, V> {
  mine: V
  current: T | null
  valuesOf: (current: T) => V
  labels: FieldLabels<V>
  display?: FieldDisplay<V>
  /** What saving does to something typed here whose stored value may not be shown, and so cannot be compared. */
  alsoReplaces?: string | null
  busy?: boolean
  onLoadLatest: () => void
  onOverwrite: () => void
  onClose: () => void
}

const boxClass = 'space-y-3 rounded-lg border border-warning/40 bg-warning/10 px-3 py-3 text-sm text-ink'

export function StaleSaveNotice<T extends StoredRecord, V>({
  mine,
  current,
  valuesOf,
  labels,
  display,
  alsoReplaces = null,
  busy = false,
  onLoadLatest,
  onOverwrite,
  onClose,
}: StaleSaveNoticeProps<T, V>) {
  if (!current)
    return (
      <div role="alert" className={boxClass}>
        <p className="font-medium">This record no longer exists.</p>
        <p>It was deleted while you were editing, so your changes cannot be saved.</p>
        <div className="flex justify-end">
          <Button type="button" disabled={busy} onClick={onClose}>
            Close
          </Button>
        </div>
      </div>
    )

  if (current.archivedAt)
    return (
      <div role="alert" className={boxClass}>
        <div>
          <p className="font-medium">This record was archived while you were editing.</p>
          <EditedStamp record={current} />
        </div>
        <p>
          It cannot be changed until it is restored.{current.archiveReason?.trim() && ` Reason: ${current.archiveReason.trim()}`}
        </p>
        <div className="flex justify-end">
          <Button type="button" disabled={busy} onClick={onClose}>
            Close
          </Button>
        </div>
      </div>
    )

  const changes = changedFields(mine, valuesOf(current), labels, display)
  const replaces = changes.length > 0 || alsoReplaces !== null

  return (
    <div role="alert" className={boxClass}>
      <div>
        <p className="font-medium">Someone else saved this record while you were editing. Your changes are still here.</p>
        <EditedStamp record={current} />
      </div>
      {changes.length > 0 && (
        <>
          <table className="w-full text-left">
            <thead className="text-xs text-ink-soft">
              <tr>
                <th className="py-1 pr-2 font-medium">Field</th>
                <th className="py-1 pr-2 font-medium">Their save</th>
                <th className="py-1 font-medium">Yours</th>
              </tr>
            </thead>
            <tbody>
              {changes.map((c) => (
                <tr key={c.key} className="border-t border-warning/20 align-top">
                  <td className="py-1 pr-2 font-medium">{c.label}</td>
                  <td className="py-1 pr-2">{c.theirs}</td>
                  <td className="py-1">{c.mine}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p>
            “Load latest” replaces your draft with their save. “Save mine over it” replaces their{' '}
            {changes.length === 1 ? 'value' : `values in these ${changes.length} fields`} with yours.
          </p>
        </>
      )}
      {alsoReplaces && <p>{alsoReplaces}</p>}
      {!replaces && <p>Their save matches yours in every field on this form, so saving yours keeps their changes.</p>}
      <div className="flex flex-wrap justify-end gap-2">
        <Button type="button" disabled={busy} onClick={onLoadLatest}>
          Load latest
        </Button>
        <Button type="button" variant={replaces ? 'danger' : 'primary'} disabled={busy} onClick={onOverwrite}>
          Save mine over it
        </Button>
      </div>
    </div>
  )
}
