import { useState } from 'react'
import { ErrorNote, Field, SavedNote } from '@/components/records/parts'
import { FormDrawer } from '@/components/records/FormDrawer'
import { Button } from '@/components/ui/Button'
import { SidePanel } from '@/components/ui/SidePanel'
import { TextArea } from '@/components/ui/TextArea'
import { Select } from '@/components/ui/Select'
import type { ReportReceipt, RoomSummary } from '../api/types'
import { useCustodians } from '../hooks/queries'
import { useReport } from '../hooks/useRoomSteps'
import { apart, inWords, MAX_NOTES, nameIn, readersOf } from '../model/words'
import type { ShownMessage } from '../model/workerProtocol'

interface Props {
  /** Left out for a concern that is about no conversation. */
  room?: RoomSummary
  message?: ShownMessage
  ownId: string
  onClose: () => void
}

export function ReportDrawer({ room, message, ownId, onClose }: Readonly<Props>) {
  const { form, report } = useReport()
  const custodians = useCustodians(!message)
  const [{ notes, remark }, setWritten] = useState({ notes: '', remark: '' })
  const [userId, setUserId] = useState('')
  /** Null once the server turned out not to have the message any more. */
  const [provable, setProvable] = useState(message ?? null)
  const [outcome, setOutcome] = useState<(ReportReceipt & { isNamed: boolean }) | null>(null)
  const giveUpProof = () => {
    if (!message) return
    setProvable(null)
    setUserId(message.sender_user_id)
    setWritten((now) => inWords(message, now.notes))
  }
  const send = () =>
    report(
      { message: provable, roomId: room?.id ?? null, userId: userId || null, notes },
      (receipt) => setOutcome({ ...receipt, isNamed: message !== undefined || userId !== '' }),
      giveUpProof,
    )
  const others = room?.people.filter((person) => person.user_id !== ownId) ?? []
  const handlers = (custodians.data ?? []).filter((person) => !others.some((other) => other.user_id === person.user_id))

  if (outcome) {
    return (
      <SidePanel open onClose={onClose} title="Report sent" footer={<Button onClick={onClose}>Close</Button>}>
        <SavedNote message="Your report is stored." />
        {outcome.has_custodian ? (
          <p className="mt-3 text-sm text-ink">
            Safeguarding staff can read it.{' '}
            {readersOf({ isNamed: outcome.isNamed, hasRoom: room !== undefined })}
          </p>
        ) : (
          <p role="alert" className="mt-3 rounded-lg bg-warning/10 px-3 py-2 text-sm text-ink">
            Nobody can handle it yet, because everyone who could may be involved. Tell the leadership of KenyaHELP by phone that a report is waiting for someone from outside.
          </p>
        )}
        {outcome.message_was_proven && <p className="mt-3 text-sm text-ink-soft">The message was checked and cannot be denied or changed later.</p>}
        <p className="mt-3 text-sm text-ink-soft">If someone is in danger now, call the police or the person responsible at once.</p>
      </SidePanel>
    )
  }
  return (
    <FormDrawer
      title={message ? 'Report this message' : 'Raise a concern'}
      submitLabel={message && !provable ? 'Send without proof' : 'Send report'}
      form={form}
      onSubmit={send}
      onClose={onClose}
    >
      {provable ? (
        <>
          <blockquote className="wrap-break-word whitespace-pre-wrap rounded-lg bg-surface-muted p-3 text-sm text-ink">{provable.text || 'A file without words'}</blockquote>
          <p className="text-sm text-ink-soft">Safeguarding staff will be able to read this message and its files, and no other message.</p>
        </>
      ) : (
        <p className="text-sm text-ink-soft">Safeguarding staff read what you write here. They cannot see the conversation itself.</p>
      )}
      {message && !provable && room && (
        <p className="text-sm text-ink">
          About <bdi>{nameIn(room, message.sender_user_id)}</bdi>. {remark}
        </p>
      )}
      {!message && (
        <Field label={room ? 'Who is it about? (optional)' : 'Is it about someone who handles reports? (optional)'}>
          <Select value={userId} onChange={setUserId}>
            <option value="">{room ? 'Nobody in particular' : 'No, or I am not sure'}</option>
            {others.map((person) => (
              <option key={person.user_id} value={person.user_id}>
                {apart(person.name || 'Someone')}
              </option>
            ))}
            {handlers.map((person) => (
              <option key={person.user_id} value={person.user_id}>
                {`${apart(person.name || 'Someone without a name')}, handles reports`}
              </option>
            ))}
          </Select>
        </Field>
      )}
      {!message && <p className="text-sm text-ink">{readersOf({ isNamed: userId !== '', hasRoom: room !== undefined })}</p>}
      <ErrorNote message={!message && custodians.isError ? 'The names of the people who handle reports could not be loaded. Close this and try again if it is about one of them.' : null} />
      <Field label={provable ? 'Anything to add (optional)' : 'What happened?'}>
        <TextArea rows={6} maxLength={MAX_NOTES} value={notes} onChange={(e) => setWritten({ notes: e.target.value, remark })} />
      </Field>
    </FormDrawer>
  )
}
