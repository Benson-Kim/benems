import { ChevronLeft, ChevronRight } from 'lucide-react'
import { useEffect } from 'react'
import { Odometer } from '@/components/ui/Odometer'
import { arrowNav } from '@/lib/arrowNav'
import { useSlidingPill } from '@/lib/useSlidingPill'
import { Select } from '@/components/ui/Select'

interface PaginationProps {
  page: number
  pageSize: number
  totalItems: number
  onPageChange: (page: number) => void
  onPageSizeChange?: (size: number) => void
  pageSizeOptions?: number[]
  itemLabel?: string
}

function pageList(page: number, pageCount: number): (number | '…')[] {
  const out = new Set<number>([1, pageCount, page, page - 1, page + 1])
  const sorted = [...out].filter((p) => p >= 1 && p <= pageCount).sort((a, b) => a - b)
  const result: (number | '…')[] = []
  sorted.forEach((p, i) => {
    if (i > 0 && p - (sorted[i - 1] as number) > 1) result.push('…')
    result.push(p)
  })
  return result
}

export function Pagination({
  page,
  pageSize,
  totalItems,
  onPageChange,
  onPageSizeChange,
  pageSizeOptions = [10, 25, 50],
  itemLabel = 'results',
}: PaginationProps) {
  const pageCount = Math.max(1, Math.ceil(totalItems / pageSize))
  const { containerRef, registerItem, markerStyle, markerClass } = useSlidingPill(page)
  const pastEnd = totalItems > 0 && page > pageCount
  useEffect(() => {
    if (pastEnd) onPageChange(pageCount)
  }, [pastEnd, pageCount, onPageChange])

  if (totalItems <= Math.min(...pageSizeOptions)) return null

  const from = (page - 1) * pageSize + 1
  const to = Math.min(page * pageSize, totalItems)

  return (
    <div className="flex flex-col items-center justify-between gap-3 sm:flex-row">
      <p className="text-sm text-ink-soft">
        Showing <Odometer value={from} className="font-medium text-ink" />
        {from < to && (
          <>
            {' '}to <Odometer value={to} className="font-medium text-ink" />
          </>
        )}{' '}
        of <span className="font-medium text-ink">{totalItems}</span> {itemLabel}
      </p>

      <div className="flex items-center gap-1.5">
        <button
          onClick={() => onPageChange(page - 1)}
          disabled={page <= 1}
          aria-label="Previous page"
          data-tooltip="Previous page"
          className="flex size-8 items-center justify-center rounded-md border border-line text-ink-soft hover:bg-surface-muted disabled:cursor-not-allowed disabled:opacity-40"
        >
          <ChevronLeft className="size-4" />
        </button>

        <div ref={containerRef} onKeyDown={(e) => arrowNav(e, true)} className="relative flex items-center gap-1.5">
          <span
            aria-hidden="true"
            className={`${markerClass} pointer-events-none absolute inset-y-0 left-0 rounded-md border border-action bg-action/10`}
            style={markerStyle}
          />
          {pageList(page, pageCount).map((p, i) =>
            p === '…' ? (
              <span key={`gap-${i}`} className="px-1 text-sm text-ink-soft">…</span>
            ) : (
              <button
                key={p}
                ref={registerItem(p)}
                onClick={() => onPageChange(p)}
                aria-current={p === page ? 'page' : undefined}
                tabIndex={p === page ? 0 : -1}
                className={`relative flex size-8 items-center justify-center rounded-md border text-sm font-medium tabular-nums transition-colors ${
                  p === page ? 'border-transparent text-action' : 'border-line text-ink hover:bg-surface-muted'
                }`}
              >
                {p}
              </button>
            )
          )}
        </div>

        <button
          onClick={() => onPageChange(page + 1)}
          disabled={page >= pageCount}
          aria-label="Next page"
          data-tooltip="Next page"
          className="flex size-8 items-center justify-center rounded-md border border-line text-ink-soft hover:bg-surface-muted disabled:cursor-not-allowed disabled:opacity-40"
        >
          <ChevronRight className="size-4" />
        </button>

        {onPageSizeChange && (
          <Select
            value={pageSize}
            onChange={(v) => onPageSizeChange(Number(v))} className="ml-2 rounded-md border border-line bg-surface py-1.5 pl-2 text-sm text-ink focus:border-action focus:outline-none"
          >
            {pageSizeOptions.map((n) => (
              <option key={n} value={n}>{n} per page</option>
            ))}
          </Select>
        )}
      </div>
    </div>
  )
}
