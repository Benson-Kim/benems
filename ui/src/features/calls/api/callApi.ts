import { recordRequest } from '@/lib/apiClient'
import { apiBaseUrl } from '@/lib/apiMode'
import { segment, withQuery } from '@/lib/records/transport'
import type { Call, CallChanges, ConsentAnswer, JoinToken, NewCall, PersonChange, RoomCallList } from './types'

/** A repeat of any of these changes nothing more: each names its own call, or sets something to a stated value. */
export function createCallApi(baseUrl: string) {
  const read = <T>(path: string, signal?: AbortSignal) => recordRequest<T>(baseUrl, path, signal ? { signal } : {})
  const send = <T>(method: 'POST' | 'PATCH', path: string, body: object, headers: Record<string, string> = {}) =>
    recordRequest<T>(baseUrl, path, { method, headers, body: JSON.stringify(body) })
  /** Moves somebody in or out of a call that is going on. To the person nothing of it is kept, so a lost answer says nothing about saving. */
  const act = <T>(path: string, body: object) => recordRequest<T>(baseUrl, path, { method: 'POST', body: JSON.stringify(body) }, { savesNothing: true })
  const call = (id: string) => `/calls/${segment(id)}`
  const person = (id: string, personId: string) => `${call(id)}/participants/${segment(personId)}`

  return {
    list: (roomId: string, signal?: AbortSignal) => read<RoomCallList>(withQuery('/calls', { room_id: roomId }), signal),
    get: (id: string, signal?: AbortSignal) => read<Call>(call(id), signal),
    create: (input: NewCall) => send<Call>('POST', '/calls', input),
    startPlanned: (id: string) => send<Call>('POST', `${call(id)}/start`, {}),
    change: (id: string, changes: CallChanges, version: number) => send<Call>('PATCH', call(id), changes, { 'If-Match': `"${version}"` }),

    join: (id: string, deviceId: string) => act<Call>(`${call(id)}/join`, { device_id: deviceId }),
    createToken: (id: string, deviceId: string) => act<JoinToken>(`${call(id)}/join-token`, { device_id: deviceId }),
    /** Ends nothing when the person has gone on with another device. */
    leave: (id: string, deviceId: string) => act<void>(`${call(id)}/leave`, { device_id: deviceId }),
    end: (id: string) => send<void>('POST', `${call(id)}/end`, {}),
    raiseHand: (id: string, raised: boolean) => act<Call>(`${call(id)}/hand`, { raised }),

    muteAll: (id: string) => act<Call>(`${call(id)}/mute-all`, {}),
    admit: (id: string, personId: string) => act<Call>(`${person(id, personId)}/admit`, {}),
    changePerson: (id: string, personId: string, change: PersonChange) => send<Call>('PATCH', person(id, personId), change),
    kick: (id: string, personId: string) => act<Call>(`${person(id, personId)}/kick`, {}),

    agreeAsOfficer: (id: string) => send<Call>('POST', `${call(id)}/recording/officers`, {}),
    answerRecording: (id: string, answer: ConsentAnswer) => send<Call>('POST', `${call(id)}/recording/consents`, answer),
  }
}

export type CallApi = ReturnType<typeof createCallApi>
export const callApi = createCallApi(apiBaseUrl)
