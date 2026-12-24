import { ChevronLeft, ChevronRight } from 'lucide-react'
import { useEffect, useEffectEvent } from 'react'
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
  /** `totalItems` is only a lower bound, because another page follows and nobody counted them all. */
  hasMore?: boolean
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
  hasMore = false,
}: PaginationProps) {
  const safeTotal = Number.isFinite(totalItems) && totalItems > 0 ? Math.floor(totalItems) : 0
  const safePageSize = Number.isFinite(pageSize) && pageSize >= 1 ? Math.floor(pageSize) : 10
  const pageCount = Math.max(1, Math.ceil(safeTotal / safePageSize))
  const safePage = Number.isFinite(page) ? Math.min(Math.max(1, Math.floor(page)), pageCount) : 1
  const { containerRef, registerItem, markerStyle, markerClass } = useSlidingPill(safePage)
  const onPageChangeEvent = useEffectEvent(onPageChange)
  const pastEnd = safeTotal > 0 && safePage !== page
  useEffect(() => {
    if (pastEnd) onPageChangeEvent(safePage)
  }, [pastEnd, safePage])

  const validSizeOptions = pageSizeOptions.filter((n) => Number.isFinite(n) && n >= 1).map((n) => Math.floor(n))
  const minPageSize = validSizeOptions.length > 0 ? Math.min(...validSizeOptions) : safePageSize
  const threshold = onPageSizeChange ? Math.min(safePageSize, minPageSize) : safePageSize
  if (safeTotal === 0 || (safeTotal <= threshold && pageCount <= 1)) return null

  const sizeOptions = Array.from(new Set([...validSizeOptions, safePageSize])).sort((a, b) => a - b)
  const from = (safePage - 1) * safePageSize + 1
  const to = Math.min(safePage * safePageSize, safeTotal)

  return (
    <div className="flex flex-col items-center justify-between gap-3 sm:flex-row">
      <p aria-live="polite" className="text-sm text-ink-soft">
        Showing <Odometer value={from} className="font-medium text-ink" />
        {from < to && (
          <>
            {' '}to <Odometer value={to} className="font-medium text-ink" />
          </>
        )}{' '}
        of {hasMore && 'more than '}
        <span className="font-medium text-ink">{hasMore ? safeTotal - 1 : safeTotal}</span> {itemLabel}
      </p>

      <nav aria-label="Pagination" className="flex items-center gap-1.5">
        <button
          type="button"
          onClick={() => onPageChange(safePage - 1)}
          disabled={safePage <= 1}
          aria-label="Previous page"
          data-tooltip="Previous page"
          className="flex size-8 items-center justify-center rounded-md border border-line text-ink-soft hover:bg-surface-muted disabled:cursor-not-allowed disabled:opacity-40"
        >
          <ChevronLeft className="size-4" aria-hidden="true" />
        </button>

        <div ref={containerRef} onKeyDown={(e) => arrowNav(e, true)} className="relative flex items-center gap-1.5">
          <span
            aria-hidden="true"
            className={`${markerClass} pointer-events-none absolute inset-y-0 left-0 rounded-md border border-action bg-action/10`}
            style={markerStyle}
          />
          {pageList(safePage, pageCount).map((p, i) =>
            p === '…' ? (
              <span key={`gap-${i}`} aria-hidden="true" className="px-1 text-sm text-ink-soft">…</span>
            ) : (
              <button
                type="button"
                key={p}
                ref={registerItem(p)}
                onClick={() => {
                  if (p !== safePage) onPageChange(p)
                }}
                aria-label={`Page ${p}`}
                aria-current={p === safePage ? 'page' : undefined}
                tabIndex={p === safePage ? 0 : -1}
                className={`relative flex h-8 min-w-8 items-center justify-center rounded-md border px-1.5 text-sm font-medium tabular-nums transition-colors ${
                  p === safePage ? 'border-transparent text-action' : 'border-line text-ink hover:bg-surface-muted'
                }`}
              >
                {p}
              </button>
            )
          )}
        </div>

        <button
          type="button"
          onClick={() => onPageChange(safePage + 1)}
          disabled={safePage >= pageCount}
          aria-label="Next page"
          data-tooltip="Next page"
          className="flex size-8 items-center justify-center rounded-md border border-line text-ink-soft hover:bg-surface-muted disabled:cursor-not-allowed disabled:opacity-40"
        >
          <ChevronRight className="size-4" aria-hidden="true" />
        </button>

        {onPageSizeChange && (
          <Select
            aria-label="Items per page"
            value={safePageSize}
            onChange={(v) => onPageSizeChange(Number(v))}
            className="ml-2 rounded-md border border-line bg-surface py-1.5 pl-2 text-sm text-ink focus:border-action focus:outline-none"
          >
            {sizeOptions.map((n) => (
              <option key={n} value={n}>{n} per page</option>
            ))}
          </Select>
        )}
      </nav>
    </div>
  )
}
