import { useEffect, useState } from 'react'
import { FileDown, Flag } from 'lucide-react'
import { ErrorNote, SavedNote } from '@/components/records/parts'
import { Button, IconButton } from '@/components/ui/Button'
import { useMessageFile } from '../hooks/useRoomSteps'
import type { ShownMessage } from '../model/workerProtocol'
import { When } from './parts'

function Picture({ file, by }: Readonly<{ file: Blob; by: string }>) {
  const [address, setAddress] = useState<string>()
  useEffect(() => {
    const made = URL.createObjectURL(file)
    // eslint-disable-next-line react-hooks/set-state-in-effect -- the address must be given back when the picture goes
    setAddress(made)
    return () => URL.revokeObjectURL(made)
  }, [file])
  return address ? <img src={address} alt={`Sent by ${by}`} className="max-h-80 max-w-full rounded-lg" /> : null
}

function MessageFile({ message, attachmentId, by }: Readonly<{ message: ShownMessage; attachmentId: string; by: string }>) {
  const { form, open, picture, isDownloaded } = useMessageFile(message, attachmentId)
  if (picture) return <Picture file={picture} by={by} />
  return (
    <div className="space-y-2">
      <Button size="sm" disabled={form.busy} onClick={open}>
        <FileDown className="size-4" aria-hidden="true" />
        {form.busy ? 'Opening…' : 'Open file'}
      </Button>
      <ErrorNote message={form.error} />
      <SavedNote message={isDownloaded ? 'Your browser has the file to save. Anyone who uses this device can open the saved copy.' : null} />
    </div>
  )
}

interface Props {
  message: ShownMessage
  isMine: boolean
  by: string
  onReport: () => void
}

export function MessageBubble({ message, isMine, by, onReport }: Readonly<Props>) {
  return (
    <li className={`max-w-prose space-y-2 rounded-lg px-4 py-3 ${isMine ? 'ml-auto bg-action/10' : 'mr-auto bg-surface-muted'}`}>
      <div className="flex items-center justify-between gap-3 text-xs text-ink-soft">
        <p>
          {isMine ? 'You' : <bdi>{by}</bdi>}, <When at={message.sent_at} />
        </p>
        {!isMine && message.refused === null && (
          <IconButton aria-label="Report this message" onClick={onReport}>
            <Flag className="size-4" />
          </IconButton>
        )}
      </div>
      {message.refused !== null ? (
        <p className="text-sm text-danger">{message.refused}</p>
      ) : (
        message.text && <p dir="auto" className="wrap-break-word whitespace-pre-wrap text-sm text-ink">{message.text}</p>
      )}
      {message.files.map((id) => (
        <MessageFile key={id} message={message} attachmentId={id} by={isMine ? 'you' : by} />
      ))}
    </li>
  )
}
