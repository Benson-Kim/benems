import { ConfirmActionDialog } from '@/components/records/ConfirmActionDialog'
import type { ProgrammeEvent } from '../api/types'
import { useEventMutations } from '../hooks/useEventMutations'
import type { Gate, PhaseCommand } from '../model/enums'
import { confirmArchive, confirmPhase, confirmRestore } from '../model/viewModels'

export type EventStep = PhaseCommand | 'ARCHIVE' | 'RESTORE'

interface Props {
  /** The event as it was when the step was chosen: that version is the one the answer applies to. */
  event: ProgrammeEvent
  step: EventStep
  unmet?: readonly Gate[]
  onClose: () => void
  onDone: (saved: ProgrammeEvent) => void
}

export function TransitionModal({ event, step, unmet, onClose, onDone }: Readonly<Props>) {
  const { form, move, archive, restore } = useEventMutations()
  const asking = step === 'ARCHIVE' ? confirmArchive(event) : step === 'RESTORE' ? confirmRestore(event) : confirmPhase(event, step, unmet)
  const confirm = (reason: string) => {
    if (step === 'ARCHIVE') archive(event, reason, onDone)
    else if (step === 'RESTORE') restore(event, onDone)
    else move(event, step, onDone)
  }
  return (
    <>
      <ConfirmActionDialog asking={asking} form={form} onConfirm={confirm} onClose={onClose} />
      {form.modal}
    </>
  )
}
