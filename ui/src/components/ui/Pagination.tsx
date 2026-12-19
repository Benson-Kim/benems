import { ChevronLeft, ChevronRight } from 'lucide-react'
import { useEffect } from 'react'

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
        Showing <span className="font-medium text-ink">{from}</span>
        {from < to && (
          <>
            {' '}to <span className="font-medium text-ink">{to}</span>
          </>
        )}{' '}
        of <span className="font-medium text-ink">{totalItems}</span> {itemLabel}
      </p>

      <div className="flex items-center gap-1.5">
        <button
          onClick={() => onPageChange(page - 1)}
          disabled={page <= 1}
          aria-label="Previous page"
          className="flex size-8 items-center justify-center rounded-md border border-line text-ink-soft hover:bg-surface-muted disabled:cursor-not-allowed disabled:opacity-40"
        >
          <ChevronLeft className="size-4" />
        </button>

        {pageList(page, pageCount).map((p, i) =>
          p === '…' ? (
            <span key={`gap-${i}`} className="px-1 text-sm text-ink-soft">…</span>
          ) : (
            <button
              key={p}
              onClick={() => onPageChange(p)}
              aria-current={p === page ? 'page' : undefined}
              className={`flex size-8 items-center justify-center rounded-md text-sm font-medium ${
                p === page
                  ? 'border border-action bg-action/10 text-action'
                  : 'border border-line text-ink hover:bg-surface-muted'
              }`}
            >
              {p}
            </button>
          )
        )}

        <button
          onClick={() => onPageChange(page + 1)}
          disabled={page >= pageCount}
          aria-label="Next page"
          className="flex size-8 items-center justify-center rounded-md border border-line text-ink-soft hover:bg-surface-muted disabled:cursor-not-allowed disabled:opacity-40"
        >
          <ChevronRight className="size-4" />
        </button>

        {onPageSizeChange && (
          <select
            value={pageSize}
            onChange={(e) => onPageSizeChange(Number(e.target.value))}
            className="ml-2 rounded-md border border-line bg-surface py-1.5 pl-2 pr-7 text-sm text-ink focus:border-action focus:outline-none"
          >
            {pageSizeOptions.map((n) => (
              <option key={n} value={n}>{n} per page</option>
            ))}
          </select>
        )}
      </div>
    </div>
  )
}
