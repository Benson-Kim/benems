import { StatusPill } from '@/components/ui/StatusPill'
import { formatDateTime } from '@/lib/dates'
import type { Figure, FigureSet } from '../api/types'

const Value = ({ figure }: Readonly<{ figure: Figure }>) =>
  figure.value === null ? <StatusPill label={figure.text} /> : <span className="tabular-nums text-ink">{figure.text}</span>

export function FigureTables({ set }: Readonly<{ set: FigureSet }>) {
  return (
    <div className="space-y-3">
      <div>
        <h3 className="wrap-break-word text-sm font-semibold text-ink">{set.title}</h3>
        <p className="text-xs text-ink-soft">
          {set.coverage} As of {formatDateTime(set.as_of)}.
        </p>
      </div>
      <p className="text-sm text-ink">
        Everyone counted: <Value figure={set.total} />
      </p>
      <div className="grid gap-4 xl:grid-cols-2">
        {set.tables.map((table) => (
          <table key={table.key} className="w-full self-start text-sm">
            <caption className="pb-1.5 text-left font-medium text-ink">
              {table.title}
              {table.definition && <span className="block text-xs font-normal text-ink-soft">{table.definition}</span>}
            </caption>
            <thead className="sr-only">
              <tr>
                <th scope="col">Group</th>
                <th scope="col">Count</th>
              </tr>
            </thead>
            <tbody>
              {table.cells.map((cell) => (
                <tr key={cell.label} className="border-t border-line">
                  <th scope="row" className="py-2 pr-3 text-left font-normal text-ink">
                    {cell.label}
                  </th>
                  <td className="py-2 text-right">
                    <Value figure={cell} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ))}
      </div>
    </div>
  )
}

export const HiddenFiguresNote = ({ smallestGroup }: Readonly<{ smallestGroup: number }>) => (
  <p className="text-xs text-ink-soft">
    A group smaller than {smallestGroup} is hidden, and so is any figure that would let one be worked out, also by comparing it with other reports.
  </p>
)
