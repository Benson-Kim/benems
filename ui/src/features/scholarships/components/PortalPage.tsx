import type { ReactNode } from 'react'
import { PreviewAs } from '@/components/portal/PreviewAs'
import { Table, type Column } from '@/components/ui/Table'
import { noPortalGraduateMessage } from '@/lib/portal'
import type { PortalApplication } from '../api/types'
import type { usePortalScholarships } from '../hooks/usePortalScholarships'
import { LoadFailure, LoadMore } from './parts'

interface Props {
  title: string
  intro: string
  portal: ReturnType<typeof usePortalScholarships>
  columns: readonly Column<PortalApplication>[]
  emptyMessage: string
  onChooseGraduate: () => void
  actions?: ReactNode
  notice?: ReactNode
}

/** The frame both of the graduate's scholarship pages share. */
export function PortalPage({ title, intro, portal, columns, emptyMessage, onChooseGraduate, actions, notice }: Readonly<Props>) {
  const { list } = portal
  const { cases } = portal
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-ink">{title}</h1>
          <p className="text-sm text-ink-soft">{intro}</p>
        </div>
        <div className="flex flex-wrap items-end gap-3">
          {portal.canPreview && (
            <PreviewAs
              graduates={portal.graduates}
              value={portal.cacheId}
              onChange={(id) => {
                onChooseGraduate()
                portal.setGraduateId(id)
              }}
            />
          )}
          {actions}
        </div>
      </div>
      {cases?.isError && !cases.isFetchNextPageError && <LoadFailure message="The graduates you can preview could not be loaded." retry={cases.refetch} busy={cases.isFetching} />}
      {cases && <LoadMore list={cases} what="graduates" />}
      {portal.isPreview && (
        <p role="note" className="rounded-lg bg-warning/10 px-4 py-3 text-sm text-ink">
          You are previewing this portal. It is read-only: only the graduate can start, change, send or withdraw an application.
        </p>
      )}
      {notice}
      {portal.isUnlinked ? (
        <p className="text-sm text-ink-soft">
          {cases && portal.canPreview ? 'Choose a graduate to preview their page.' : noPortalGraduateMessage(portal.canPreview)}
        </p>
      ) : list.isError ? (
        <LoadFailure message="Your applications could not be loaded. Try again shortly." retry={list.refetch} busy={list.isFetching} />
      ) : (
        <div className="space-y-4">
          <Table columns={columns} rows={portal.applications} rowKey={(a) => a.id} loading={list.isPending} emptyMessage={emptyMessage} />
          <LoadMore list={list} what="applications" />
        </div>
      )}
    </div>
  )
}
