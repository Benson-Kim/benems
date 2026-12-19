import { useState } from 'react'
import { Link } from 'react-router-dom'
import { keepPreviousData, useQuery, useQueryClient } from '@tanstack/react-query'
import { Table, type Column, type SortState } from '@/components/ui/Table'
import { TabPanel, Tabs } from '@/components/ui/Tabs'
import { Pagination } from '@/components/ui/Pagination'
import { formatDate } from '@/lib/dates'
import { UserFacingError } from '@/lib/errors'
import { ConflictError } from '@/lib/mockStore'
import {
  archiveMessage,
  deleteMessage,
  fetchMessages,
  markMessageRead,
  restoreMessage,
  type MessageRow,
  type MessageView,
} from '@/lib/messages'
import { Button } from '@/components/ui/Button'
import { buttonClass } from '@/lib/buttonStyles'

const pageSize = 10

export function MessageInbox({ recipientId }: { recipientId: string }) {
  const queryClient = useQueryClient()
  const [view, setView] = useState<MessageView>('inbox')
  const [page, setPage] = useState(1)
  const [sort, setSort] = useState<SortState | null>(null)
  const [error, setError] = useState<string | null>(null)
  const { data, isPending, isError } = useQuery({
    queryKey: ['messages', recipientId, view, page, sort],
    queryFn: () => fetchMessages({ recipientId, view, page, pageSize, sort }),
    placeholderData: keepPreviousData,
  })

  const run = async (action: () => Promise<unknown>) => {
    setError(null)
    try {
      await action()
    } catch (err) {
      if (err instanceof ConflictError) setError('This message changed in another tab. The list now shows the latest.')
      else setError(err instanceof UserFacingError ? err.message : 'This change could not be saved. Try again.')
    }
    void queryClient.invalidateQueries({ queryKey: ['messages'] })
  }

  const remove = (m: MessageRow) => {
    if (window.confirm('Delete this message for good? It cannot be restored.')) void run(() => deleteMessage(recipientId, m.id, m.version))
  }

  const columns: Column<MessageRow>[] = [
    {
      header: 'Notice',
      sortKey: 'notice',
      accessor: (m) => (
        <div className={m.read ? 'text-ink-soft' : 'font-semibold text-ink'}>
          <span className="block text-xs uppercase tracking-wide text-ink-soft">{m.topic}</span>
          {m.text}
        </div>
      ),
    },
    { header: 'Reference', sortKey: 'reference', accessor: (m) => m.recordId },
    { header: 'Sent', sortKey: 'sent', accessor: (m) => formatDate(m.sentAt) },
    {
      header: 'Actions',
      align: 'right',
      accessor: (m) => (
        <div className="flex justify-end gap-2">
          <Link
            to={m.path}
            className={buttonClass('secondary', 'sm')}
            onClick={() => {
              if (!m.read) void markMessageRead(recipientId, m.id, m.version, true).catch(() => undefined)
            }}
          >
            Open
          </Link>
          {view === 'inbox' ? (
            <>
              <Button type="button" onClick={() => void run(() => markMessageRead(recipientId, m.id, m.version, !m.read))}>
                {m.read ? 'Mark unread' : 'Mark read'}
              </Button>
              <Button type="button" onClick={() => void run(() => archiveMessage(recipientId, m.id, m.version))}>
                Archive
              </Button>
            </>
          ) : (
            <>
              <Button type="button" onClick={() => void run(() => restoreMessage(recipientId, m.id, m.version))}>
                Restore
              </Button>
              <Button type="button" onClick={() => remove(m)}>
                Delete
              </Button>
            </>
          )}
        </div>
      ),
    },
  ]

  const tabs = [
    { value: 'inbox', label: 'Inbox', count: data?.unread },
    { value: 'archived', label: 'Archived' },
  ]

  return (
    <div className="space-y-6">
      <Tabs
        id="messages"
        items={tabs}
        value={view}
        onChange={(v) => {
          setView(v as MessageView)
          setPage(1)
        }}
      />
      <TabPanel id="messages" items={tabs} value={view} className="space-y-6">
        {error && (
          <p role="alert" className="rounded-lg bg-danger/10 px-3 py-2 text-sm text-danger">
            {error}
          </p>
        )}
        {isError ? (
          <p role="alert" className="text-sm text-danger">Messages could not be loaded. Reload the page to try again.</p>
        ) : (
          <Table
            columns={columns}
            rows={data?.rows ?? []}
            rowKey={(m) => m.id}
            loading={isPending}
            emptyMessage={view === 'inbox' ? 'No messages. You are up to date.' : 'No archived messages.'}
            sort={sort}
            onSortChange={(next) => {
              setSort(next)
              setPage(1)
            }}
          />
        )}
        {(data?.total ?? 0) > pageSize && (
          <Pagination page={page} pageSize={pageSize} totalItems={data?.total ?? 0} onPageChange={setPage} itemLabel="messages" />
        )}
      </TabPanel>
    </div>
  )
}
