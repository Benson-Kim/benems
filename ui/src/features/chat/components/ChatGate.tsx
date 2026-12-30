import { useEffect, useId, useState, type ReactNode } from 'react'
import { KeyRound, LockKeyhole, MonitorSmartphone, TriangleAlert, type LucideIcon } from 'lucide-react'
import { Link } from 'react-router-dom'
import { ConfirmActionDialog } from '@/components/records/ConfirmActionDialog'
import { ErrorNote, TextField } from '@/components/records/parts'
import { Button } from '@/components/ui/Button'
import { Checkbox } from '@/components/ui/Toggles'
import { useSignedInUser } from '@/lib/session'
import { useChat, useChatUpdates } from '../hooks/useChat'
import { usePeopleKeys } from '../hooks/queries'
import { useDeviceSteps } from '../hooks/useDeviceSteps'
import { useAcceptKeys } from '../hooks/useRoomSteps'

const MAX_LABEL = 80

function Panel({ icon: Icon, title, children }: Readonly<{ icon: LucideIcon; title: string; children: ReactNode }>) {
  const titleId = useId()
  return (
    <section aria-labelledby={titleId} className="mx-auto max-w-xl space-y-4 rounded-xl border border-line bg-surface p-6">
      <h2 id={titleId} className="flex items-center gap-2 text-lg font-semibold text-ink">
        <Icon className="size-5 text-action" aria-hidden="true" />
        {title}
      </h2>
      {children}
    </section>
  )
}

function useMustUsePasskey(): boolean {
  const { requiresPasskey, hasSafeguardingGrant } = useSignedInUser()
  return requiresPasskey || hasSafeguardingGrant
}

function AddThisBrowser() {
  const mustUsePasskey = useMustUsePasskey()
  const { session } = useChat()
  const { form, enroll } = useDeviceSteps('add this browser to your conversations')
  const [label, setLabel] = useState('')
  const [wantsPasskey, setWantsPasskey] = useState(true)
  const withPasskey = mustUsePasskey || wantsPasskey
  useEffect(() => session.dropDraft, [session])
  return (
    <Panel icon={MonitorSmartphone} title="Use conversations in this browser">
      <p className="text-sm text-ink-soft">
        Messages are encrypted between the people in a conversation. KenyaHELP’s server cannot read them. This browser gets its own keys, so only add one that you
        use yourself.
      </p>
      <TextField label="Name for this browser" value={label} maxLength={MAX_LABEL} placeholder="For example, office laptop" disabled={form.busy} onChange={setLabel} />
      {mustUsePasskey ? (
        <p className="text-sm text-ink">Your role needs a passkey to protect conversations. You will be asked for it each time you open them.</p>
      ) : (
        <div>
          <Checkbox label="Protect them with my passkey" checked={wantsPasskey} disabled={form.busy} onChange={(e) => setWantsPasskey(e.target.checked)} />
        </div>
      )}
      {!withPasskey && <p className="text-sm text-ink-soft">Without a passkey, anyone who can use this browser may be able to read the messages kept in it, even after you sign out.</p>}
      <ErrorNote message={form.error} />
      <Button variant="primary" disabled={form.busy} onClick={() => enroll(label.trim(), withPasskey)}>
        {form.busy ? 'Adding…' : 'Add this browser'}
      </Button>
      {form.modal}
    </Panel>
  )
}

function Unlock() {
  const { form, unlock } = useDeviceSteps('unlock your conversations')
  return (
    <Panel icon={LockKeyhole} title="Your conversations are locked">
      <p className="text-sm text-ink-soft">Use the passkey you added this browser with.</p>
      <ErrorNote message={form.error} />
      <Button variant="primary" disabled={form.busy} onClick={unlock}>
        {form.busy ? 'Unlocking…' : 'Unlock'}
      </Button>
      <ClearBrowser>If you no longer have that passkey, these messages cannot be opened. You can clear this browser and add it again.</ClearBrowser>
      {form.modal}
    </Panel>
  )
}

/** The way out when this browser's messages cannot be opened any more, or should not be kept. */
function ClearBrowser({ children }: Readonly<{ children: ReactNode }>) {
  const { form, forget } = useDeviceSteps('clear this browser')
  const [isAsking, setIsAsking] = useState(false)
  return (
    <div className="space-y-3 border-t border-line pt-4">
      <p className="text-sm text-ink-soft">{children}</p>
      <Button variant="danger-ghost" disabled={form.busy} onClick={() => setIsAsking(true)}>
        Clear this browser
      </Button>
      <ConfirmActionDialog
        asking={
          isAsking
            ? {
                title: 'Clear this browser?',
                consequence: 'The messages kept in it are deleted. Only a backup you made earlier brings them back here.',
                confirm: 'Delete its messages',
                permanent: true,
              }
            : null
        }
        form={form}
        onConfirm={forget}
        onClose={() => {
          form.clear()
          setIsAsking(false)
        }}
      />
    </div>
  )
}

function Removed() {
  return (
    <Panel icon={TriangleAlert} title="This browser was removed from your conversations">
      <p className="text-sm text-ink-soft">It gets no new messages.</p>
      <ClearBrowser>To use it again, clear it and add it once more.</ClearBrowser>
    </Panel>
  )
}

/** A role given after this browser was added may ask for more than it was added with. */
function NeedsPasskey() {
  return (
    <section className="space-y-3 rounded-xl border border-warning/40 bg-warning/10 p-4 text-sm text-ink">
      <p>
        Your role needs a passkey to protect conversations, and this browser was added without one. You cannot write from it until you add it again with a passkey.
      </p>
      <ClearBrowser>
        To keep your newest messages, make a backup under <Link to="/chat/devices">Chat devices</Link> first.
      </ClearBrowser>
    </section>
  )
}

/** Shown when this browser saw both lists, and when somebody it writes with was shown another. A server put back to an
 * earlier copy shows another list too, and only people can tell that from somebody reading along. */
function TwoKeyLists() {
  const { form, startLogAgain } = useDeviceSteps('read the list of keys again')
  const [isAsking, setIsAsking] = useState(false)
  const close = () => {
    form.clear()
    setIsAsking(false)
  }
  return (
    <div className="space-y-3 rounded-xl border border-danger/30 bg-danger/10 p-4 text-sm text-danger">
      <p role="alert" className="flex items-start gap-3">
        <KeyRound className="mt-0.5 size-5 shrink-0" aria-hidden="true" />
        The server showed two different lists of device keys. Someone may be trying to read along. Do not write anything here, and tell KenyaHELP in person or by
        phone.
      </p>
      <Button size="sm" disabled={form.busy} onClick={() => setIsAsking(true)}>
        Read the list again
      </Button>
      <ConfirmActionDialog
        asking={
          isAsking
            ? {
                title: 'Did KenyaHELP tell you why?',
                consequence:
                  'Go on only if someone you know at KenyaHELP told you, in person or by phone, that the server was put back to an earlier copy. This browser then believes the list the server shows now. Your messages stay. Compare numbers again with the people you write to.',
                confirm: 'They told me, read it again',
              }
            : null
        }
        form={form}
        onConfirm={startLogAgain}
        onClose={close}
      />
    </div>
  )
}

function OwnNewDevice({ ownId }: Readonly<{ ownId: string }>) {
  const { data } = usePeopleKeys([ownId])
  const { form, accept } = useAcceptKeys()
  if (data?.[0]?.standing !== 'changed') return null
  return (
    <div role="alert" className="space-y-3 rounded-xl border border-warning/40 bg-warning/10 p-4 text-sm text-ink">
      <p>
        A new device was added to your account. It can read what is written to you from now on. If it was not you, <Link to="/chat/devices">remove it now</Link>.
      </p>
      <Button size="sm" disabled={form.busy} onClick={() => accept(ownId, null)}>
        It was me
      </Button>
      <ErrorNote message={form.error} />
    </div>
  )
}

/** Shows conversations once this browser can open them, and until then what somebody has to do first. */
export function ChatGate({ children }: Readonly<{ children: ReactNode }>) {
  const { phase, isForked, session, ownId } = useChat()
  const mustUsePasskey = useMustUsePasskey()
  useChatUpdates()
  switch (phase.kind) {
    case 'starting':
      return (
        <p role="status" className="text-sm text-ink-soft">
          Opening your conversations…
        </p>
      )
    case 'none':
      return <AddThisBrowser />
    case 'locked':
      return <Unlock />
    case 'removed':
      return <Removed />
    case 'elsewhere':
      return (
        <Panel icon={MonitorSmartphone} title="Conversations are open in another tab">
          <p className="text-sm text-ink-soft">Only one tab at a time can use this browser’s keys.</p>
          <Button variant="primary" onClick={() => void session.takeOver()}>
            Use them here
          </Button>
        </Panel>
      )
    case 'ended':
      return (
        <Panel icon={MonitorSmartphone} title="Conversations were closed in this tab">
          <p className="text-sm text-ink-soft">They were opened in another tab, or the browser stopped them. Reload the page to use them here.</p>
          <Button variant="primary" onClick={() => window.location.reload()}>
            Reload
          </Button>
        </Panel>
      )
    case 'failed':
      return (
        <Panel icon={TriangleAlert} title="Conversations could not be opened">
          <ErrorNote message={phase.message} />
          <Button variant="primary" onClick={() => void session.open()}>
            Try again
          </Button>
          <ClearBrowser>If this keeps happening, what this browser stored may be damaged. You can clear it and add it again.</ClearBrowser>
        </Panel>
      )
    case 'ready':
      return (
        <>
          {isForked && (
            <TwoKeyLists />
          )}
          {mustUsePasskey && !phase.withPasskey && <NeedsPasskey />}
          <OwnNewDevice ownId={ownId} />
          {children}
        </>
      )
  }
}
