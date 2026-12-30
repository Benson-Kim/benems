import { useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { triggerDownload } from '@/lib/fileSave'
import { newIdempotencyKey } from '@/lib/idempotency'
import { chatApi } from '../api/chatApi'
import { codeOf, type OutgoingFile } from '../api/roomKeeper'
import { NO_PROOF, sendReport, type ReportDraft } from '../api/reporting'
import type { Capacity, NewRoom, ReportReceipt, RoomSummary } from '../api/types'
import { prepared } from '../model/pictures'
import type { ShownMessage } from '../model/workerProtocol'
import { useChat, useChatKeys } from './useChat'
import { useChatWrite } from './useChatWrite'

export type RoomDraft = Omit<NewRoom, 'group_id' | 'group_info' | 'device_id'>

export function useOpenRoom() {
  const { session } = useChat()
  const { form, run } = useChatWrite('start a conversation')
  const open = (draft: RoomDraft, onSaved: (roomId: string) => void) =>
    run({ intent: ['open', draft], send: () => session.rooms().open(draft), fallback: 'The conversation could not be started. Try again.', onSaved })
  return { form, open }
}

/** Who is in a room, and what it is called. */
export function useRoomSteps(room: RoomSummary) {
  const { session, ownId } = useChat()
  const { form, run } = useChatWrite('change this conversation')
  return {
    form,
    rename: (title: string, onSaved: () => void) =>
      run({ intent: ['rename', title], send: () => chatApi.renameRoom(room.id, title), fallback: 'The name could not be saved. Try again.', onSaved }),
    add: (userId: string, capacity: Capacity, onSaved: () => void) =>
      run({
        intent: ['add', userId, capacity],
        send: async () => {
          await chatApi.addPerson(room.id, { user_id: userId, capacity })
          await session.rooms().letIn(room.id, [userId]).catch(() => undefined)
        },
        fallback: 'This person could not be added. Try again.',
        onSaved,
      }),
    remove: (userId: string, onSaved: () => void) =>
      run({
        intent: ['remove', userId],
        send: async () => {
          await chatApi.removePerson(room.id, userId)
          // Whoever writes or catches up next takes their devices out, and nobody can write before that
          if (userId !== ownId) await session.rooms().clearOut(room.id).catch(() => undefined)
        },
        fallback: 'This person could not be removed. Try again.',
        onSaved,
      }),
  }
}

/** Says that somebody's keys are theirs: after comparing the safety number, or without. */
export function useAcceptKeys() {
  const { session } = useChat()
  const keys = useChatKeys()
  const { form, run } = useChatWrite('accept these keys')
  const accept = (userId: string, compared: string[] | null, onSaved?: () => void) =>
    run({
      intent: ['accept', userId, compared],
      send: () => session.ask('acceptKeys', { user_id: userId, compared }),
      refresh: [keys.allTrust, keys.safetyNumber(userId)],
      fallback: 'This could not be saved. Try again.',
      onSaved,
    })
  return { form, accept }
}

export interface ChosenFile {
  name: string
  sent: OutgoingFile
}

export function useComposer(roomId: string) {
  const { session } = useChat()
  const client = useQueryClient()
  const { allTrust } = useChatKeys()
  const [files, setFiles] = useState<ChosenFile[]>([])
  const [text, setText] = useState('')
  const messages = useChatWrite('send this message')
  const uploads = useChatWrite('send this file')
  return {
    text,
    setText,
    files,
    busy: messages.form.busy || uploads.form.busy,
    isAdding: uploads.form.busy,
    error: messages.form.error ?? uploads.form.error,
    modal: messages.form.modal,
    drop: (file: ChosenFile) => setFiles((now) => now.filter((one) => one !== file)),
    addFile: (file: File) =>
      uploads.run({
        intent: ['file', file.name, file.size, file.lastModified],
        send: async () => session.rooms().addFile(roomId, await prepared(file)),
        refresh: [],
        fallback: 'The file could not be sent. Try again.',
        onSaved: (sent) => setFiles((now) => [...now, { name: file.name, sent }]),
      }),
    send: () => {
      if (!text.trim() && files.length === 0) return
      messages.run({
        intent: ['send', text, files.map((file) => file.sent.attachment_id)],
        send: async () => {
          await session
            .rooms()
            .send(roomId, text.trim(), files.map((file) => file.sent))
            .catch((error: unknown) => {
              // The device came to light only now, so its warning is not on screen yet
              if (codeOf(error) === 'keys_changed') void client.invalidateQueries({ queryKey: allTrust })
              throw error
            })
          setText('')
          setFiles([])
        },
        fallback: 'Your message could not be sent. Try again.',
      })
    },
  }
}

const ENDINGS = { 'image/png': 'png', 'image/jpeg': 'jpg', 'image/webp': 'webp', 'application/pdf': 'pdf' } as const

/** Opens a file of a message. A picture is given back to be shown; anything else is only ever saved. */
export function useMessageFile(message: ShownMessage, attachmentId: string) {
  const { session } = useChat()
  const { form, run } = useChatWrite('open this file')
  const [picture, setPicture] = useState<Blob | null>(null)
  const [isDownloaded, setIsDownloaded] = useState(false)
  const open = () =>
    run({
      intent: ['open', attachmentId],
      send: async () => {
        const ciphertext = await chatApi.getFile(attachmentId)
        const { type, bytes } = await session.ask('openFile', { room_id: message.room_id, seq: message.seq, attachment_id: attachmentId, ciphertext }, [ciphertext.buffer])
        const file = new Blob([bytes], { type })
        if (type === 'application/pdf') {
          triggerDownload(`message-file-${message.sent_at.slice(0, 10)}.${ENDINGS[type]}`, file)
          setIsDownloaded(true)
        } else setPicture(file)
      },
      refresh: [],
      record: 'file',
      fallback: 'The file could not be opened. Try again.',
    })
  return { form, open, picture, isDownloaded }
}

/** Reports a message with the proof of what it said, or a concern in the person's own words. */
export function useReport() {
  const { session } = useChat()
  const { form, run } = useChatWrite('report this')
  // The same id for the same words, so a report that is sent twice arrives once and one that was added to arrives as well
  const sent = useRef<{ id: string; words: string } | null>(null)
  const report = (about: ReportDraft, onSaved: (receipt: ReportReceipt) => void, onNoProof: () => void) => {
    if (!about.message && !about.notes.trim()) {
      form.refuse('Say what happened.')
      return
    }
    run({
      intent: ['report', about],
      send: async () => {
        const { message } = about
        const words = JSON.stringify([message?.id, about.roomId, about.userId, about.notes.trim()])
        if (sent.current?.words !== words) sent.current = { id: newIdempotencyKey(), words }
        return sendReport({ api: chatApi, ask: session.ask }, sent.current.id, about).catch((error: unknown) => {
          if (codeOf(error) === NO_PROOF) onNoProof()
          throw error
        })
      },
      refresh: [],
      record: 'message',
      fallback: 'The report could not be sent. Try again.',
      onSaved,
    })
  }
  return { form, report }
}
