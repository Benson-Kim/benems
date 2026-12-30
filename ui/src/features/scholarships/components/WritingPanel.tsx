import { useState, type ReactNode } from 'react'
import { LeaveDialog } from '@/components/records/LeaveDialog'
import { Button } from '@/components/ui/Button'
import { SidePanel } from '@/components/ui/SidePanel'
import { PanelActivityContext, usePanelActivity } from '../hooks/panelActivity'

interface Props {
  title: string
  subtitle: string
  width: string
  onClose: () => void
  children: ReactNode
}

/** A panel of forms. It stays open until a running save is answered, so a failure is never closed away unseen. */
export function WritingPanel({ title, subtitle, width, onClose, children }: Readonly<Props>) {
  const { activity, isSaving, isUnsaved, notice } = usePanelActivity()
  const [isAsking, setIsAsking] = useState(false)
  const close = () => {
    if (isSaving) return
    if (isUnsaved) setIsAsking(true)
    else onClose()
  }
  return (
    <SidePanel
      open
      onClose={close}
      title={title}
      subtitle={subtitle}
      width={width}
      footer={
        <>
          <p role="status" className="mr-auto text-sm text-danger">
            {notice}
          </p>
          <Button disabled={isSaving} onClick={close}>
            Close
          </Button>
        </>
      }
    >
      <PanelActivityContext value={activity}>{children}</PanelActivityContext>
      <LeaveDialog
        open={isAsking}
        title="Close without saving?"
        loses="What you have written here has not been saved, and closing loses it."
        onStay={() => setIsAsking(false)}
        onLeave={onClose}
      />
    </SidePanel>
  )
}
