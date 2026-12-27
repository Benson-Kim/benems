import { fileFetch, recordRequest, type FileResponse } from '@/lib/apiClient'
import { failure } from '@/lib/authHttp'
import { apiBaseUrl } from '@/lib/apiMode'
import { segment, withQuery } from '@/lib/records/transport'
import type { CursorPage } from '@/lib/records/types'
import type { Bytes } from '../model/bytes'
import type { Backup, Change, OutgoingMessage } from '../model/workerProtocol'
import type {
  Capacity,
  ChannelPolicy,
  ClaimedKey,
  Custodian,
  Device,
  Envelope,
  KeyLogPart,
  MinorPolicy,
  NewDevice,
  NewReport,
  NewRoom,
  Person,
  Referral,
  Report,
  ReportReceipt,
  ReportStatus,
  ReportSummary,
  Room,
  RoomSummary,
  StoredBackup,
  Welcome,
} from './types'

/** The most entries one answer holds. */
const ENVELOPES = 200
export const LOG_ENTRIES = 500
export const ROOMS = 50
const REPORTS = 25
const BINARY = 'application/octet-stream'

interface Items<T> {
  items: T[]
}

export interface EnvelopePage extends Items<Envelope> {
  /** An answer ends early once its messages are large. */
  has_more: boolean
}

/**
 * Each write names its own id or changes nothing when it is repeated, so none of them carries an idempotency key.
 */
export function createChatApi(baseUrl: string) {
  const read = <T>(path: string, signal?: AbortSignal) => recordRequest<T>(baseUrl, path, signal ? { signal } : {})
  const send = <T>(method: 'POST' | 'PUT' | 'PATCH' | 'DELETE', path: string, body?: object) =>
    recordRequest<T>(baseUrl, path, { method, ...(body === undefined ? {} : { body: JSON.stringify(body) }) })
  const list = async <T>(path: string, signal?: AbortSignal) => (await read<Items<T>>(path, signal)).items

  const device = (id: string) => `/chat/devices/${segment(id)}`
  const room = (id: string) => `/chat/rooms/${segment(id)}`
  const report = (id: string) => `/chat/reports/${segment(id)}`
  const referral = (id: string) => `/chat/referrals/${segment(id)}`

  const bytesOf = (answer: FileResponse, fallback: string): Bytes => {
    if (!answer.bytes) throw failure(answer, fallback)
    return new Uint8Array(answer.bytes)
  }
  const fetchFile = async (path: string, body: object, fallback: string) =>
    bytesOf(await fileFetch(baseUrl, path, { method: 'POST', body: JSON.stringify(body) }), fallback)

  return {
    listDevices: (signal?: AbortSignal) => list<Device>('/chat/devices', signal),
    createDevice: (device: NewDevice) => send<Device>('POST', '/chat/devices', device),
    confirmDevice: (id: string, byDeviceId: string, signature: string) => send<Device>('POST', `${device(id)}/confirm`, { by_device_id: byDeviceId, signature }),
    revokeDevice: (id: string) => send<Device>('POST', `${device(id)}/revoke`, {}),
    addKeyPackages: (id: string, packages: string[], lastResort: string | null) =>
      send<{ one_time_keys_left: number }>('POST', `${device(id)}/key-packages`, { packages, last_resort: lastResort }),
    listWelcomes: (deviceId: string) => list<Welcome>(`${device(deviceId)}/welcomes`),
    deleteWelcome: (deviceId: string, id: string) => send<void>('DELETE', `${device(deviceId)}/welcomes/${segment(id)}`),
    getKeyLog: (after: number) => read<KeyLogPart>(withQuery('/chat/key-log', { after_sequence: after, limit: LOG_ENTRIES })),

    findPeople: ({ search, beneficiaryId, onlyCleared }: { search: string; beneficiaryId: string | null; onlyCleared: boolean }, signal?: AbortSignal) =>
      list<Person>(withQuery('/chat/people', { search: search.trim(), beneficiary_id: beneficiaryId, only_cleared: onlyCleared }), signal),
    listRooms: (before: string | null, signal?: AbortSignal) => list<RoomSummary>(withQuery('/chat/rooms', { before, limit: ROOMS }), signal),
    getRoom: (id: string, signal?: AbortSignal) => read<Room>(room(id), signal),
    createRoom: (input: NewRoom) => send<Room>('POST', '/chat/rooms', input),
    renameRoom: (id: string, title: string) => send<Room>('PATCH', room(id), { title }),
    addPerson: (id: string, person: { user_id: string; capacity: Capacity }) => send<Room>('POST', `${room(id)}/participants`, person),
    removePerson: (id: string, userId: string) => send<void>('DELETE', `${room(id)}/participants/${segment(userId)}`),
    getGroupInfo: (id: string) => read<{ epoch: number; group_info: string }>(`${room(id)}/group-info`),
    claimKeys: async (id: string, userId: string) => (await send<Items<ClaimedKey>>('POST', `${room(id)}/key-packages`, { user_id: userId })).items,

    listEnvelopes: (id: string, after: number) => read<EnvelopePage>(withQuery(`${room(id)}/envelopes`, { after_seq: after, limit: ENVELOPES })),
    sendMessage: (id: string, deviceId: string, message: OutgoingMessage) => send<Envelope>('POST', `${room(id)}/messages`, { ...message, device_id: deviceId }),
    sendCommit: (id: string, deviceId: string, change: Change) => send<Envelope>('POST', `${room(id)}/commits`, { ...change, device_id: deviceId }),
    markRead: (id: string, upTo: number) => send<{ last_read_seq: number }>('POST', `${room(id)}/read`, { up_to_seq: upTo }),

    addFile: async (roomId: string, ciphertext: Bytes, sha256: string): Promise<string> => {
      const { id } = await send<{ id: string }>('POST', `${room(roomId)}/attachments`, { size: ciphertext.length, sha256 })
      const init = { method: 'PUT', headers: { 'Content-Type': BINARY }, body: ciphertext }
      bytesOf(await fileFetch(baseUrl, `/chat/attachments/${segment(id)}/bytes`, init), 'The file could not be sent. Try again.')
      return id
    },
    getFile: async (id: string): Promise<Bytes> => {
      const file = `/chat/attachments/${segment(id)}`
      const { token } = await send<{ token: string }>('POST', `${file}/tokens`, {})
      return fetchFile(`${file}/download`, { token }, 'The file could not be opened. Try again.')
    },

    getBackup: () => read<StoredBackup>('/chat/key-backup'),
    storeBackup: (backup: Backup, expectedVersion: number) => send<StoredBackup>('PUT', '/chat/key-backup', { ...backup, expected_version: expectedVersion }),
    deleteBackup: () => send<void>('DELETE', '/chat/key-backup'),

    listCustodians: (signal?: AbortSignal) => list<Custodian>('/chat/custodians', signal),
    createReport: (input: NewReport) => send<ReportReceipt>('POST', '/chat/reports', input),
    listReports: (status: ReportStatus | null, cursor: string | null, signal?: AbortSignal) =>
      read<CursorPage<ReportSummary>>(withQuery('/chat/reports', { status, cursor, limit: REPORTS }), signal),
    getReport: (id: string, signal?: AbortSignal) => read<Report>(report(id), signal),
    moveReport: (id: string, status: ReportStatus, outcome: string) => send<Report>('PATCH', report(id), { status, outcome }),
    getEvidence: (id: string, fileId: string) => fetchFile(`${report(id)}/files/${segment(fileId)}/download`, {}, 'The file could not be opened. Try again.'),
    listReferrals: (reportId: string, signal?: AbortSignal) => list<Referral>(`${report(reportId)}/referrals`, signal),
    createReferral: (reportId: string, recipient: string, takesUnscanned: boolean) =>
      send<Referral>('POST', `${report(reportId)}/referrals`, { recipient, takes_unscanned_files: takesUnscanned }),
    decideReferral: (id: string, approve: boolean) => send<Referral>('POST', `${referral(id)}/decision`, { approve }),
    getArchive: async (id: string): Promise<Bytes> => {
      const { token } = await send<{ token: string }>('POST', `${referral(id)}/tokens`, {})
      return fetchFile(`${referral(id)}/download`, { token }, 'The archive could not be collected. Try again.')
    },
    listPolicies: (signal?: AbortSignal) => list<ChannelPolicy>('/chat/channel-policies', signal),
    proposePolicy: (choice: MinorPolicy, assessment: string) => send<ChannelPolicy>('POST', '/chat/channel-policies', { choice, assessment }),
    decidePolicy: (id: string, approve: boolean) => send<ChannelPolicy>('POST', `/chat/channel-policies/${segment(id)}/decision`, { approve }),
  }
}

export type ChatApi = ReturnType<typeof createChatApi>
export const chatApi = createChatApi(apiBaseUrl)
