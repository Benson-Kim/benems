import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Table, type Column, type SortState } from '@/components/ui/Table'
import { TabPanel, Tabs } from '@/components/ui/Tabs'
import { Pagination } from '@/components/ui/Pagination'
import { formatDate } from '@/lib/dates'
import { sectionFor } from '@/lib/nav'
import { toSafeInternalPath } from '@/lib/routeState'
import { canAccessPage } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'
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
import { Modal } from '@/components/ui/Modal'
import { useKept } from '@/components/ui/usePresence'
import { buttonClass } from '@/lib/buttonStyles'

const pageSize = 10

export function MessageInbox({ recipientId }: { recipientId: string }) {
  const tabsId = useId()
  const user = useSignedInUser()
  const queryClient = useQueryClient()
  const [view, setView] = useState<MessageView>('inbox')
  const [page, setPage] = useState(1)
  const [sort, setSort] = useState<SortState | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const busyRef = useRef(false)
  const mountedRef = useRef(true)
  const recipientRef = useRef(recipientId)
  useLayoutEffect(() => {
    recipientRef.current = recipientId
  }, [recipientId])
  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
    }
  }, [])
  const [deleteTarget, setDeleteTarget] = useState<MessageRow | null>(null)
  const keptDeleteTarget = useKept(deleteTarget)

  const [prevRecipientId, setPrevRecipientId] = useState(recipientId)
  if (recipientId !== prevRecipientId) {
    setPrevRecipientId(recipientId)
    setPage(1)
    setError(null)
    setDeleteTarget(null)
  }
  const { data, isLoading, isError, isFetching, isPlaceholderData, refetch } = useQuery({
    queryKey: ['messages', recipientId, view, page, sort],
    queryFn: () => fetchMessages({ recipientId, view, page, pageSize, sort }),
    enabled: Boolean(recipientId),
    placeholderData: (prev, prevQuery) =>
      prevQuery?.queryKey[1] === recipientId && prevQuery?.queryKey[2] === view ? prev : undefined,
  })

  const lastPage = Math.max(1, Math.ceil((data?.total ?? 0) / pageSize))
  if (data && !isPlaceholderData && page > lastPage) {
    setPage(lastPage)
  }

  const run = async (action: () => Promise<unknown>) => {
    if (busyRef.current) return
    const startedRecipient = recipientId
    busyRef.current = true
    setBusy(true)
    setError(null)
    try {
      await action()
    } catch (err) {
      if (mountedRef.current && recipientRef.current === startedRecipient) {
        if (err instanceof ConflictError) setError('This message changed in another tab. The list now shows the latest.')
        else setError(err instanceof UserFacingError ? err.message : 'This change could not be saved. Try again.')
      }
    } finally {
      busyRef.current = false
      if (mountedRef.current) setBusy(false)
      void queryClient.invalidateQueries({ queryKey: ['messages'] })
    }
  }

  const remove = (m: MessageRow) => setDeleteTarget(m)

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
          {(() => {
            const safePath = toSafeInternalPath(m.path)
            if (!safePath) return null
            const targetSection = sectionFor(safePath)
            if (targetSection && !canAccessPage(user, targetSection.label, safePath)) return null
            return (
              <Link
                to={safePath}
                className={buttonClass('secondary', 'sm')}
                onClick={() => {
                  if (!m.read) {
                    void markMessageRead(recipientId, m.id, m.version, true)
                      .catch(() => undefined)
                      .finally(() => {
                        void queryClient.invalidateQueries({ queryKey: ['messages'] })
                      })
                  }
                }}
              >
                Open
              </Link>
            )
          })()}
          {view === 'inbox' ? (
            <>
              <Button type="button" disabled={busy} onClick={() => void run(() => markMessageRead(recipientId, m.id, m.version, !m.read))}>
                {m.read ? 'Mark unread' : 'Mark read'}
              </Button>
              <Button type="button" disabled={busy} onClick={() => void run(() => archiveMessage(recipientId, m.id, m.version))}>
                Archive
              </Button>
            </>
          ) : (
            <>
              <Button type="button" disabled={busy} onClick={() => void run(() => restoreMessage(recipientId, m.id, m.version))}>
                Restore
              </Button>
              <Button type="button" disabled={busy} onClick={() => remove(m)}>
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
        id={tabsId}
        aria-label="Message views"
        items={tabs}
        value={view}
        onChange={(v) => {
          setView(v as MessageView)
          setPage(1)
          setError(null)
        }}
      />
      <TabPanel id={tabsId} items={tabs} value={view} className="space-y-6">
        {error && (
          <p role="alert" className="rounded-lg bg-danger/10 px-3 py-2 text-sm text-danger">
            {error}
          </p>
        )}
        {isError ? (
          <div className="flex flex-wrap items-center gap-3">
            <p role="alert" className="text-sm text-danger">Messages could not be loaded. Try again shortly.</p>
            <Button type="button" size="sm" disabled={isFetching} onClick={() => void refetch()}>
              {isFetching ? 'Trying again…' : 'Try again'}
            </Button>
          </div>
        ) : (
          <>
            <Table
              columns={columns}
              rows={data?.rows ?? []}
              rowKey={(m) => m.id}
              loading={isLoading}
              emptyMessage={view === 'inbox' ? 'No messages. You are up to date.' : 'No archived messages.'}
              sort={sort}
              onSortChange={(next) => {
                setSort(next)
                setPage(1)
              }}
            />
            {(data?.total ?? 0) > pageSize && (
              <Pagination page={page} pageSize={pageSize} totalItems={data?.total ?? 0} onPageChange={setPage} itemLabel="messages" />
            )}
          </>
        )}
      </TabPanel>

      <Modal
        open={deleteTarget !== null}
        onClose={() => setDeleteTarget(null)}
        title="Delete message permanently"
        size="sm"
        footer={
          <div className="flex justify-end gap-2">
            <Button type="button" onClick={() => setDeleteTarget(null)}>Cancel</Button>
            <Button
              type="button"
              variant="danger"
              disabled={!deleteTarget || busy}
              onClick={() => {
                if (!deleteTarget || busyRef.current) return
                const target = deleteTarget
                setDeleteTarget(null)
                void run(() => deleteMessage(recipientId, target.id, target.version))
              }}
            >
              Delete message
            </Button>
          </div>
        }
      >
        <p className="text-sm text-ink-soft">
          This permanently deletes the message &ldquo;{keptDeleteTarget?.topic}&rdquo;. It cannot be restored.
        </p>
      </Modal>
    </div>
  )
}
