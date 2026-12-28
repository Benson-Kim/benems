import { Select } from '@/components/ui/Select'
import { useFigures } from '../hooks/queries'
import { mentionOf } from '../model/figures'

interface Props {
  /** Names the text the figure is added to, for example "the introduction". */
  to: string
  disabled?: boolean
  onAdd: (mention: string) => void
}

/** Adds a number that the system fills in, so nobody types one that goes out of date. */
export function FigureSelect({ to, disabled, onAdd }: Readonly<Props>) {
  const { data: figures = [], isError } = useFigures()
  if (isError) return <p className="text-xs text-danger">The system’s figures could not be loaded. Reload the page to add one.</p>
  if (!figures.length) return null
  return (
    <Select aria-label={`Add a figure from the system to ${to}`} value="" disabled={disabled} placeholder="Add a figure from the system…" onChange={(mention) => mention && onAdd(mention)}>
      {figures.map((figure) => (
        <option key={figure.key} value={mentionOf(figure)}>
          {`${figure.label}: ${figure.words} now`}
        </option>
      ))}
    </Select>
  )
}
