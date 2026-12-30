import { useState } from 'react'
import { ConfirmActionDialog } from '@/components/records/ConfirmActionDialog'
import { FormDrawer } from '@/components/records/FormDrawer'
import { Loaded } from '@/components/records/Loaded'
import { PageHeading } from '@/components/records/PageHeading'
import { ErrorNote, SavedNote, TextField } from '@/components/records/parts'
import { Button } from '@/components/ui/Button'
import { StatusPill } from '@/components/ui/StatusPill'
import type { Device } from '../api/types'
import { useChatDevices } from '../hooks/queries'
import { useChat } from '../hooks/useChat'
import { useBackup, useDeviceSteps } from '../hooks/useDeviceSteps'
import { ChatGate } from './ChatGate'
import { When } from './parts'
import { RecoveryCodeModal } from './RecoveryCodeModal'

const MAX_CODE = 100

function DeviceRow({ device, isThis, busy, onConfirm, onRemove }: Readonly<{ device: Device; isThis: boolean; busy: boolean; onConfirm: () => void; onRemove: () => void }>) {
  const isConfirmed = device.approved_by_passkey || device.confirmed_by_device_id !== null
  return (
    <li className="flex flex-wrap items-center justify-between gap-3 p-4">
      <div className="space-y-1 text-sm text-ink">
        <p className="font-medium">
          {device.label || 'Unnamed browser'}
          {isThis && ' (this browser)'}
        </p>
        <p className="text-xs text-ink-soft">
          Added <When at={device.enrolled_at} />
          {device.approved_by_passkey && ', approved with a passkey'}
        </p>
        {!isConfirmed && !isThis && <p className="text-xs text-warning">If you did not add this browser, remove it now.</p>}
      </div>
      <div className="flex items-center gap-2">
        {isConfirmed && <StatusPill label="Confirmed" tone="bg-success/10 text-success" />}
        {!isConfirmed && !isThis && <StatusPill label="Not confirmed" tone="bg-warning/10 text-warning" />}
        {device.confirmed_by_device_id === null && !isThis && (
          <Button size="sm" disabled={busy} onClick={onConfirm}>
            It is mine
          </Button>
        )}
        <Button size="sm" variant="danger-ghost" disabled={busy} onClick={onRemove}>
          Remove
        </Button>
      </div>
    </li>
  )
}

function Devices({ ownDeviceId }: Readonly<{ ownDeviceId: string }>) {
  const { form, confirm, revoke } = useDeviceSteps('change your chat devices')
  const [removing, setRemoving] = useState<Device | null>(null)
  return (
    <section className="space-y-3">
      <h2 className="text-lg font-semibold text-ink">Your browsers</h2>
      {!removing && <ErrorNote message={form.error} />}
      <Loaded query={useChatDevices()} what="Your browsers">
        {(devices) => (
          <ul className="divide-y divide-line rounded-xl border border-line bg-surface">
            {devices
              .filter((device) => device.revoked_at === null)
              .map((device) => (
                <DeviceRow
                  key={device.id}
                  device={device}
                  isThis={device.id === ownDeviceId}
                  busy={form.busy}
                  onConfirm={() => confirm(device.id, ownDeviceId)}
                  onRemove={() => setRemoving(device)}
                />
              ))}
          </ul>
        )}
      </Loaded>
      <p className="text-xs text-ink-soft">You can use conversations in up to five browsers.</p>
      <ConfirmActionDialog
        asking={
          removing && {
            title: `Remove ${removing.label || 'this browser'}?`,
            consequence: 'It gets no new messages. What it has already received stays on it until it is cleared.',
            confirm: 'Remove',
            permanent: true,
          }
        }
        form={form}
        onConfirm={() => removing && revoke(removing.id, () => setRemoving(null))}
        onClose={() => {
          form.clear()
          setRemoving(null)
        }}
      />
      {form.modal}
    </section>
  )
}

function RestoreDrawer({ onRestored, onClose }: Readonly<{ onRestored: (messages: number) => void; onClose: () => void }>) {
  const { form, restore } = useBackup()
  const [code, setCode] = useState('')
  const submit = () => (code.trim() ? restore(code.trim(), onRestored) : form.refuse('Type your recovery code.'))
  return (
    <FormDrawer title="Restore your backup" submitLabel="Restore" form={form} onSubmit={submit} onClose={onClose}>
      <p className="text-sm text-ink-soft">Type the code you kept when you made the backup.</p>
      <TextField label="Recovery code" value={code} maxLength={MAX_CODE} onChange={setCode} />
    </FormDrawer>
  )
}

function BackupSection() {
  const { form, remove } = useBackup()
  const [open, setOpen] = useState<'make' | 'restore' | 'delete' | null>(null)
  const [saved, setSaved] = useState<string | null>(null)
  const finish = (message: string) => {
    setSaved(message)
    setOpen(null)
  }
  return (
    <section className="space-y-3">
      <h2 className="text-lg font-semibold text-ink">Backup</h2>
      <p className="text-sm text-ink-soft">The server cannot give you your earlier messages. An encrypted backup lets you read the newest of them on another one.</p>
      <SavedNote message={saved} />
      <div className="flex flex-wrap gap-2">
        <Button variant="primary" onClick={() => setOpen('make')}>
          Back up now
        </Button>
        <Button onClick={() => setOpen('restore')}>Restore a backup</Button>
        <Button variant="danger-ghost" onClick={() => setOpen('delete')}>
          Delete the backup
        </Button>
      </div>
      {open === 'make' && <RecoveryCodeModal onClose={() => setOpen(null)} />}
      {open === 'restore' && (
        <RestoreDrawer
          onRestored={(messages) => finish(messages === 1 ? '1 message was restored.' : `${messages} messages were restored.`)}
          onClose={() => setOpen(null)}
        />
      )}
      <ConfirmActionDialog
        asking={
          open === 'delete'
            ? {
                title: 'Delete your backup?',
                consequence: 'It cannot be brought back, and its recovery code stops working. Messages on your browsers stay.',
                confirm: 'Delete',
                permanent: true,
              }
            : null
        }
        form={form}
        onConfirm={() => remove(() => finish('Your backup was deleted.'))}
        onClose={() => {
          form.clear()
          setOpen(null)
        }}
      />
      {form.modal}
    </section>
  )
}

function Ready() {
  const { phase } = useChat()
  if (phase.kind !== 'ready') return null
  return (
    <div className="space-y-8">
      <Devices ownDeviceId={phase.deviceId} />
      <BackupSection />
    </div>
  )
}

export function ChatDevicesPage() {
  return (
    <div className="space-y-6">
      <PageHeading title="Chat devices" back={{ to: '/chat', label: 'Conversations' }}>
        The browsers that can read your conversations.
      </PageHeading>
      <ChatGate>
        <Ready />
      </ChatGate>
    </div>
  )
}
