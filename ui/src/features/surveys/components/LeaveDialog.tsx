import { Button } from '@/components/ui/Button'
import { Modal } from '@/components/ui/Modal'

export function LeaveDialog({ open, onStay, onLeave }: Readonly<{ open: boolean; onStay: () => void; onLeave: () => void }>) {
  return (
    <Modal
      open={open}
      size="sm"
      onClose={onStay}
      title="Leave without saving?"
      footer={
        <>
          <Button onClick={onStay}>Stay here</Button>
          <Button variant="danger" onClick={onLeave}>
            Leave
          </Button>
        </>
      }
    >
      <p className="text-sm text-ink">Your changes to this survey have not been saved, and leaving loses them.</p>
    </Modal>
  )
}
