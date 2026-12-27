import { recordRequest } from '@/lib/apiClient'
import { apiBaseUrl } from '@/lib/apiMode'
import { segment, withQuery } from '@/lib/records/transport'
import type { Call, CallChanges, CallSummary, ConsentAnswer, JoinToken, NewCall, PersonChange } from './types'

/** A repeat of any of these changes nothing more: each names its own call, or sets something to a stated value. */
export function createCallApi(baseUrl: string) {
  const read = <T>(path: string, signal?: AbortSignal) => recordRequest<T>(baseUrl, path, signal ? { signal } : {})
  const send = <T>(method: 'POST' | 'PATCH', path: string, body: object, headers: Record<string, string> = {}) =>
    recordRequest<T>(baseUrl, path, { method, headers, body: JSON.stringify(body) })
  const call = (id: string) => `/calls/${segment(id)}`
  const person = (id: string, personId: string) => `${call(id)}/participants/${segment(personId)}`

  return {
    list: async (roomId: string, signal?: AbortSignal) => (await read<{ items: CallSummary[] }>(withQuery('/calls', { room_id: roomId }), signal)).items,
    get: (id: string, signal?: AbortSignal) => read<Call>(call(id), signal),
    create: (input: NewCall) => send<Call>('POST', '/calls', input),
    startPlanned: (id: string) => send<Call>('POST', `${call(id)}/start`, {}),
    change: (id: string, changes: CallChanges, version: number) => send<Call>('PATCH', call(id), changes, { 'If-Match': `"${version}"` }),

    join: (id: string, deviceId: string) => send<Call>('POST', `${call(id)}/join`, { device_id: deviceId }),
    createToken: (id: string, deviceId: string) => send<JoinToken>('POST', `${call(id)}/join-token`, { device_id: deviceId }),
    /** Ends nothing when the person has gone on with another device. */
    leave: (id: string, deviceId: string) => send<void>('POST', `${call(id)}/leave`, { device_id: deviceId }),
    end: (id: string) => send<void>('POST', `${call(id)}/end`, {}),
    raiseHand: (id: string, raised: boolean) => send<Call>('POST', `${call(id)}/hand`, { raised }),

    muteAll: (id: string) => send<Call>('POST', `${call(id)}/mute-all`, {}),
    admit: (id: string, personId: string) => send<Call>('POST', `${person(id, personId)}/admit`, {}),
    changePerson: (id: string, personId: string, change: PersonChange) => send<Call>('PATCH', person(id, personId), change),
    kick: (id: string, personId: string) => send<Call>('POST', `${person(id, personId)}/kick`, {}),

    agreeAsOfficer: (id: string) => send<Call>('POST', `${call(id)}/recording/officers`, {}),
    answerRecording: (id: string, answer: ConsentAnswer) => send<Call>('POST', `${call(id)}/recording/consents`, answer),
  }
}

export type CallApi = ReturnType<typeof createCallApi>
export const callApi = createCallApi(apiBaseUrl)
