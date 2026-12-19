import type { Notice } from './useRecordAction'

export function ActionNotice({ notice }: { notice: Notice | null }) {
  if (!notice) return null
  return (
    <p
      role={notice.tone}
      className={`rounded-lg px-3 py-2 text-sm ${notice.tone === 'alert' ? 'bg-danger/10 text-danger' : 'bg-success/10 text-success'}`}
    >
      {notice.text}
    </p>
  )
}
