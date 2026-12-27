import { triggerDownload } from '@/lib/fileSave'
import { chatApi } from '../api/chatApi'
import { useChat, useChatKeys } from './useChat'
import { useChatWrite } from './useChatWrite'

/** Adding, opening, confirming and removing the browsers somebody chats from. */
export function useDeviceSteps(purpose: string) {
  const { session } = useChat()
  const { form, run } = useChatWrite(purpose)
  const refresh = [useChatKeys().devices]
  return {
    form,
    enroll: (label: string, withPasskey: boolean) =>
      run({
        intent: ['enroll', label, withPasskey],
        // Confirmed first, so the passkey's secret does not wait in the page meanwhile
        stepUp: true,
        send: () => session.enroll(label, withPasskey),
        fallback: 'This browser could not be added. Try again.',
      }),
    unlock: () => run({ intent: ['unlock'], send: session.unlock, refresh: [], fallback: 'Your conversations could not be unlocked. Try again.' }),
    forget: () => run({ intent: ['forget'], send: session.forget, fallback: 'This browser could not be cleared. Try again.' }),
    startLogAgain: () => run({ intent: ['log'], send: session.startLogAgain, fallback: 'The list could not be read again. Try again.' }),
    confirm: (deviceId: string, byDeviceId: string) =>
      run({
        intent: ['confirm', deviceId],
        send: async () => {
          await session.followLog()
          const { signature } = await session.ask('confirmDevice', { device_id: deviceId })
          return chatApi.confirmDevice(deviceId, byDeviceId, signature)
        },
        refresh,
        record: 'device',
        fallback: 'The device could not be confirmed. Try again.',
      }),
    revoke: (deviceId: string, onSaved: () => void) =>
      run({ intent: ['revoke', deviceId], send: () => session.revoke(deviceId), refresh, record: 'device', fallback: 'The device could not be removed. Try again.', onSaved }),
  }
}

/** The one copy of what a new device cannot get from anywhere else, sealed under a code only this person has. */
export function useBackup() {
  const { session } = useChat()
  const { form, run } = useChatWrite('back up your conversations')
  return {
    form,
    make: (onSaved: (code: string) => void) =>
      run({
        intent: ['backup'],
        stepUp: true,
        send: async () => {
          const version = await session.getBackupVersion()
          const { code, backup } = await session.ask('makeBackup', null)
          await chatApi.storeBackup(backup, version).catch(async (error: unknown) => {
            // The last code stops working once this is stored, so the new one must be shown even if the answer was lost
            const stored = await chatApi.getBackup().catch(() => null)
            if (stored?.ciphertext !== backup.ciphertext) throw error
          })
          return code
        },
        refresh: [],
        record: 'backup',
        fallback: 'The backup could not be stored. Try again.',
        onSaved,
      }),
    restore: (code: string, onSaved: (messages: number) => void) =>
      run({
        intent: ['restore', code],
        stepUp: true,
        send: async () => {
          const { kdf_profile, salt, nonce, ciphertext, key_commit_tag } = await chatApi.getBackup()
          await session.followLog()
          return session.ask('openBackup', { code, backup: { kdf_profile, salt, nonce, ciphertext, key_commit_tag } })
        },
        record: 'backup',
        fallback: 'The backup could not be opened. Try again.',
        onSaved: ({ messages }) => onSaved(messages),
      }),
    remove: (onSaved: () => void) =>
      run({ intent: ['remove'], stepUp: true, send: chatApi.deleteBackup, refresh: [], record: 'backup', fallback: 'The backup could not be deleted. Try again.', onSaved }),
    saveCode: (code: string) =>
      triggerDownload('conversation-recovery-code.txt', new Blob([`Recovery code for your KenyaHELP conversations\n\n${code}\n`], { type: 'text/plain;charset=utf-8' })),
  }
}
