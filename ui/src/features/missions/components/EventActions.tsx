import { useState, type ReactNode } from 'react'
import { Button } from '@/components/ui/Button'
import type { ProgrammeEvent } from '../api/types'
import { commandLabels, label, type Gate } from '../model/enums'
import { canArchive } from '../model/viewModels'
import { TransitionModal, type EventStep } from './TransitionModal'

interface Props {
  event: ProgrammeEvent
  unmet?: readonly Gate[]
  onDone: (note: string) => void
  children?: ReactNode
}

/** The steps the server offers this person for one event, each explained before it happens. */
export function EventActions({ event, unmet, onDone, children }: Readonly<Props>) {
  const [asking, setAsking] = useState<{ event: ProgrammeEvent; step: EventStep } | null>(null)
  const ask = (step: EventStep) => () => setAsking({ event, step })
  return (
    <div className="flex flex-wrap gap-2">
      {children}
      {event.allowed_commands.map((command) => (
        <Button key={command} onClick={ask(command)}>
          {commandLabels[command]}
        </Button>
      ))}
      {canArchive(event) && <Button onClick={ask('ARCHIVE')}>Archive</Button>}
      {event.can_edit && event.archived_at && <Button onClick={ask('RESTORE')}>Restore</Button>}
      {asking && (
        <TransitionModal
          {...asking}
          unmet={unmet}
          onClose={() => setAsking(null)}
          onDone={(saved) => {
            const { step } = asking
            setAsking(null)
            onDone(step === 'ARCHIVE' ? `${saved.title} is archived.` : step === 'RESTORE' ? `${saved.title} is restored.` : `${saved.title} is ${label(saved.phase).toLowerCase()}.`)
          }}
        />
      )}
    </div>
  )
}
