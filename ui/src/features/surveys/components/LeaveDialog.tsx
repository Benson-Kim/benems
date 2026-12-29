import { Button } from '@/components/ui/Button'
import { Modal } from '@/components/ui/Modal'

interface Props {
  open: boolean
  title?: string
  /** What leaving loses. */
  loses?: string
  onStay: () => void
  onLeave: () => void
}

export function LeaveDialog({
  open,
  title = 'Leave without saving?',
  loses = 'Your changes to this survey have not been saved, and leaving loses them.',
  onStay,
  onLeave,
}: Readonly<Props>) {
  return (
    <Modal
      open={open}
      size="sm"
      onClose={onStay}
      title={title}
      footer={
        <>
          <Button onClick={onStay}>Stay here</Button>
          <Button variant="danger" onClick={onLeave}>
            Leave
          </Button>
        </>
      }
    >
      <p className="text-sm text-ink">{loses}</p>
    </Modal>
  )
}
