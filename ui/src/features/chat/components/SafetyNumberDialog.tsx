import { Loaded } from '@/components/records/Loaded'
import { ErrorNote } from '@/components/records/parts'
import { Button } from '@/components/ui/Button'
import { Modal } from '@/components/ui/Modal'
import { useSafetyNumber } from '../hooks/queries'
import { useAcceptKeys } from '../hooks/useRoomSteps'
import { apart } from '../model/words'
import { Digits } from './parts'

interface Props {
  person: { id: string; name: string }
  onClose: () => void
}

/** Compared by voice or face to face, because anything sent through this app could be changed along with the keys. */
export function SafetyNumberDialog({ person, onClose }: Readonly<Props>) {
  const number = useSafetyNumber(person.id)
  const { form, accept } = useAcceptKeys()
  return (
    <Modal
      open
      onClose={onClose}
      title={`Check it is really ${apart(person.name)}`}
      footer={
        <>
          <Button disabled={form.busy} onClick={onClose}>
            Not now
          </Button>
          <Button variant="primary" disabled={form.busy || !number.data} onClick={() => accept(person.id, number.data ?? null, onClose)}>
            The numbers match
          </Button>
        </>
      }
    >
      <div className="space-y-3 text-sm text-ink">
        <p>
          Call <bdi>{person.name}</bdi> or meet them, and read these numbers to each other. Do not compare them in a message.
        </p>
        <Loaded query={number} what="The numbers">
          {(groups) => <Digits groups={groups} />}
        </Loaded>
        <p className="text-ink-soft">If they differ, someone may be reading along. Stop writing, and tell KenyaHELP in person or by phone.</p>
        <ErrorNote message={form.error} />
      </div>
    </Modal>
  )
}
