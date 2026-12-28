import type { Definition, Figure } from '../api/types'
import { namesFigure } from '../model/figures'
import { LoadFailure } from './parts'

interface Props {
  definition: Definition
  figures: readonly Figure[] | undefined
  failed: boolean
  busy: boolean
  retry: () => unknown
}

/** Says why names in braces stand where people will read numbers. */
export function FiguresNote({ definition, figures, failed, busy, retry }: Readonly<Props>) {
  if (figures || !namesFigure(definition)) return null
  if (failed) return <LoadFailure message="The system’s figures could not be loaded, so their names are shown in braces." retry={retry} busy={busy} />
  return (
    <p role="status" className="text-sm text-ink-soft">
      Loading the system’s figures. Until then their names are shown in braces.
    </p>
  )
}
