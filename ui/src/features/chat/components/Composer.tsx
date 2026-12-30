import { useId, useRef, type KeyboardEvent, type SubmitEvent } from 'react'
import { Paperclip, X } from 'lucide-react'
import { ErrorNote } from '@/components/records/parts'
import { Button, IconButton } from '@/components/ui/Button'
import { TextArea } from '@/components/ui/TextArea'
import { labelClass } from '@/lib/formStyles'
import type { Room } from '../api/types'
import { useComposer } from '../hooks/useRoomSteps'
import { MAX_TEXT, MOST_FILES } from '../model/franking'
import { FILE_TYPES } from '../model/pictures'
import { whoCannotReadYet } from '../model/words'

interface Props {
  room: Room
  ownId: string
  /** Someone has keys that must be looked at first. What was written stays. */
  mustAccept: boolean
}

export function Composer({ room, ownId, mustAccept }: Readonly<Props>) {
  const fieldId = useId()
  const chooser = useRef<HTMLInputElement>(null)
  const { text, setText, files, busy, isAdding, error, modal, drop, addFile, send } = useComposer(room.id)
  const cannotRead = whoCannotReadYet(room, ownId)

  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (!busy && !mustAccept) send()
  }
  const sendOnEnter = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key !== 'Enter' || e.shiftKey || e.nativeEvent.isComposing) return
    e.preventDefault()
    if (!busy && !mustAccept) send()
  }

  return (
    <form onSubmit={submit} className="space-y-3 border-t border-line p-4">
      <label htmlFor={fieldId} className={labelClass}>
        Message
      </label>
      <TextArea id={fieldId} rows={2} value={text} maxLength={MAX_TEXT} disabled={busy && !isAdding} onKeyDown={sendOnEnter} onChange={(e) => setText(e.target.value)} />
      {files.length > 0 && (
        <ul className="flex flex-wrap gap-2">
          {files.map((file) => (
            <li key={file.sent.attachment_id} className="flex items-center gap-1 rounded-lg border border-line py-1 pl-3 pr-1 text-xs text-ink">
              <span className="max-w-48 truncate">{file.name}</span>
              <IconButton aria-label={`Leave out ${file.name}`} onClick={() => drop(file)}>
                <X className="size-4" />
              </IconButton>
            </li>
          ))}
        </ul>
      )}
      <ErrorNote message={error} />
      {cannotRead && <p className="text-sm text-ink">{cannotRead}</p>}
      {mustAccept && <p className="text-sm text-ink">Compare the new numbers or accept the new device above before you can write.</p>}
      <div className="flex items-center justify-between gap-3">
        <input
          ref={chooser}
          type="file"
          accept={FILE_TYPES}
          className="sr-only"
          tabIndex={-1}
          aria-hidden="true"
          onChange={(e) => {
            const [file] = e.target.files ?? []
            // Cleared, so choosing the same file again counts as a choice
            e.target.value = ''
            if (file) addFile(file)
          }}
        />
        <Button size="sm" disabled={busy || files.length >= MOST_FILES} onClick={() => chooser.current?.click()}>
          <Paperclip className="size-4" aria-hidden="true" />
          {isAdding ? 'Adding…' : 'Add picture or PDF'}
        </Button>
        <Button type="submit" variant="primary" disabled={busy || mustAccept || (!text.trim() && files.length === 0)}>
          {busy && !isAdding ? 'Sending…' : 'Send'}
        </Button>
      </div>
      {modal}
    </form>
  )
}
