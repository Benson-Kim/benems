import { useEffect, useMemo } from 'react'
import { useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { useWrite } from '@/components/records/useWrite'
import { useChat } from '@/features/chat'
import { wordsFor } from '@/lib/records/failures'
import { useSignedInUser } from '@/lib/session'
import { callApi } from '../api/callApi'
import { callKeys } from '../api/keys'
import type { Call, CallChanges, NewCall, PersonChange } from '../api/types'
import { consentAnswer } from '../model/consent'

export function useCallKeys() {
  const user = useSignedInUser()
  return useMemo(() => callKeys(user), [user])
}

/** A slower answer never replaces a newer one that is already on screen. */
export function keepCall(client: QueryClient, keys: ReturnType<typeof callKeys>, call: Call): void {
  client.setQueryData<Call>(keys.call(call.id), (shown) => (shown && shown.version > call.version ? shown : call))
}

/** A change of a call arrives as a change of its conversation. */
function useReadAgain(roomId: string | undefined) {
  const client = useQueryClient()
  const keys = useCallKeys()
  const { session } = useChat()
  useEffect(() => {
    if (!roomId) return undefined
    return session.watch((changed) => {
      if (changed === null || changed === roomId) void client.invalidateQueries({ queryKey: keys.all })
    })
  }, [client, keys, session, roomId])
}

/** The calls of a conversation that are open or planned. */
export function useRoomCalls(roomId: string) {
  useReadAgain(roomId)
  return useQuery({ queryKey: useCallKeys().room(roomId), queryFn: ({ signal }) => callApi.list(roomId, signal) })
}

export function useCall(id: string) {
  const query = useQuery({ queryKey: useCallKeys().call(id), queryFn: ({ signal }) => callApi.get(id, signal) })
  useReadAgain(query.data?.room_id)
  return query
}

interface Step<T> {
  /** What makes this change this one. */
  intent: readonly unknown[]
  send: (key: string) => Promise<T>
  fallback: string
  stepUp?: boolean
  onSaved?: (saved: T) => void
}

function useCallWrite(purpose: string) {
  const client = useQueryClient()
  const { all } = useCallKeys()
  const { save, ...form } = useWrite(purpose)
  const run = <T>({ intent, send, fallback, stepUp, onSaved }: Step<T>) => {
    const settle = () => client.invalidateQueries({ queryKey: all })
    save<T>({ intent, send, settle, onStale: () => void settle(), fallback, words: wordsFor('call'), stepUp }, onSaved)
  }
  return { form, run }
}

export type CallDraft = Omit<NewCall, 'id' | 'device_id'>

export function useOpenCall() {
  const { phase } = useChat()
  const { form, run } = useCallWrite('start a call')
  const open = (draft: CallDraft, onSaved: (call: Call) => void) => {
    if (phase.kind !== 'ready') return
    const { deviceId } = phase
    run({
      intent: ['open', draft],
      // The key stays the same while the same call is tried again, so it can name the call and none is made twice
      send: (key) => callApi.create({ ...draft, id: key, device_id: deviceId }),
      fallback: 'The call could not be started. Try again.',
      onSaved,
    })
  }
  return { form, open }
}

/** What whoever leads a call can do to it and to the people in it. */
export function useCallSteps(call: Call) {
  const { form, run } = useCallWrite('change this call')
  const { id, version } = call
  const fallback = 'This could not be saved. Try again.'
  return {
    form,
    startPlanned: () => run({ intent: ['start'], send: () => callApi.startPlanned(id), fallback: 'The call could not be started. Try again.' }),
    change: (changes: CallChanges) => run({ intent: ['change', changes, version], send: () => callApi.change(id, changes, version), fallback }),
    muteAll: (onSaved?: () => void) => run({ intent: ['mute-all'], send: () => callApi.muteAll(id), fallback, onSaved }),
    admit: (personId: string) => run({ intent: ['admit', personId], send: () => callApi.admit(id, personId), fallback: 'This person could not be let in. Try again.' }),
    changePerson: (personId: string, change: PersonChange) =>
      run({ intent: ['person', personId, change], send: () => callApi.changePerson(id, personId, change), fallback }),
    kick: (personId: string, onSaved?: () => void) =>
      run({ intent: ['kick', personId], send: () => callApi.kick(id, personId), fallback: 'This person could not be taken out. Try again.', onSaved }),
    end: (onSaved?: () => void) => run({ intent: ['end'], send: () => callApi.end(id), fallback: 'The call could not be ended. Try again.', onSaved }),
    raiseHand: (raised: boolean) => run({ intent: ['hand', raised], send: () => callApi.raiseHand(id, raised), fallback: 'Your hand could not be raised. Try again.' }),
  }
}

export function useRecordingSteps({ id }: Call) {
  const { form, run } = useCallWrite('agree to a recording')
  return {
    form,
    agreeAsOfficer: () => run({ intent: ['officer'], send: () => callApi.agreeAsOfficer(id), fallback: 'Your agreement could not be saved. Try again.', stepUp: true }),
    withdraw: (onSaved?: () => void) =>
      run({
        intent: ['withdraw'],
        send: async () => callApi.answerRecording(id, await consentAnswer('WITHDRAWN')),
        fallback: 'Your answer could not be saved. Try again.',
        onSaved,
      }),
  }
}
