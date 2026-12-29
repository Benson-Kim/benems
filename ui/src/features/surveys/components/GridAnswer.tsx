import { useId } from 'react'
import type { Answer, MatrixGrid } from '../api/types'
import { ChoiceGroup } from './ChoiceGroup'
import { inTrayClass, trayClass } from './choiceStyles'

interface Props {
  name: string
  question: MatrixGrid
  chosen: Record<string, string | boolean>
  disabled?: boolean
  onChange: (value: Answer) => void
}

// From the width of the question, not of the window: a preview is narrow on a wide screen. Spelled out in full, because
// the styles are made from the names found in the text.
const FEW = {
  head: '@lg:grid',
  rows: '@lg:space-y-0',
  row: '@lg:grid @lg:items-center @lg:gap-0 @lg:rounded-none @lg:border-0 @lg:p-0 @lg:odd:bg-surface-muted',
  title: '@lg:mb-0 @lg:px-3 @lg:py-2.5 @lg:font-normal',
  cells: '@lg:contents',
  cell: '@lg:self-stretch @lg:px-0 @lg:has-focus-visible:-outline-offset-2',
  marker: '@lg:bg-transparent',
  word: '@lg:sr-only',
  ring: '@lg:block',
}
const SEVERAL = {
  head: '@2xl:grid',
  rows: '@2xl:space-y-0',
  row: '@2xl:grid @2xl:items-center @2xl:gap-0 @2xl:rounded-none @2xl:border-0 @2xl:p-0 @2xl:odd:bg-surface-muted',
  title: '@2xl:mb-0 @2xl:px-3 @2xl:py-2.5 @2xl:font-normal',
  cells: '@2xl:contents',
  cell: '@2xl:self-stretch @2xl:px-0 @2xl:has-focus-visible:-outline-offset-2',
  marker: '@2xl:bg-transparent',
  word: '@2xl:sr-only',
  ring: '@2xl:block',
}
const CARDS = { head: '', rows: '', row: '', title: '', cells: '', cell: '', marker: '', word: '', ring: '' }
const LONGEST_HEADING = 14

function shapeFor(columns: MatrixGrid['columns']) {
  if (columns.length > 7 || columns.some(({ label }) => label.length > LONGEST_HEADING)) return CARDS
  return columns.length > 5 ? SEVERAL : FEW
}

/** A table where there is room for one, and one card for each row where there is not. */
export function GridAnswer({ name, question: { rows, columns }, chosen, disabled, onChange }: Readonly<Props>) {
  const id = useId()
  const shape = shapeFor(columns)
  const across = { gridTemplateColumns: `minmax(0, 2fr) repeat(${columns.length}, minmax(0, 1fr))` }
  return (
    <div className="@container">
      <div aria-hidden="true" style={across} className={`hidden border-b border-line pb-2 text-center text-xs font-medium text-ink-soft ${shape.head}`}>
        <span />
        {columns.map((column) => (
          <span key={column.id} className="self-end px-0.5 wrap-break-word">
            {column.label}
          </span>
        ))}
      </div>
      <div className={`space-y-3 ${shape.rows}`}>
        {rows.map((row) => (
          <ChoiceGroup
            key={row.id}
            value={String(chosen[row.id] ?? '')}
            aria-labelledby={`${id}-${row.id}`}
            style={across}
            className={`rounded-lg border border-line p-3 ${shape.row}`}
            markerClass={`rounded-md bg-action ${shape.marker}`}
            mark={<span className={`hidden size-5 rounded-full border-[6px] border-action bg-surface ${shape.ring}`} />}
          >
            {(register) => (
              <>
                <p id={`${id}-${row.id}`} className={`mb-2 text-sm font-medium wrap-break-word text-ink ${shape.title}`}>
                  {row.label}
                </p>
                <div className={`flex w-fit max-w-full flex-wrap ${trayClass} ${shape.cells}`}>
                  {columns.map((column) => (
                    <label key={column.id} ref={register(column.id)} className={`${inTrayClass} px-4 ${shape.cell}`}>
                      <input
                        type="radio"
                        name={`${name}-${row.id}`}
                        value={column.id}
                        className="peer radio-input"
                        checked={chosen[row.id] === column.id}
                        disabled={disabled}
                        onChange={() => onChange({ ...chosen, [row.id]: column.id })}
                      />
                      <span aria-hidden="true" className={`hidden size-5 rounded-full border-[1.5px] border-ink-soft/60 peer-checked:opacity-0 ${shape.ring}`} />
                      <span className={shape.word}>{column.label}</span>
                    </label>
                  ))}
                </div>
              </>
            )}
          </ChoiceGroup>
        ))}
      </div>
    </div>
  )
}
