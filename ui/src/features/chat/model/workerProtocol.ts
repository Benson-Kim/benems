import type { Bytes } from './bytes'
import type { SafeFileType } from './fileInspection'
import type { KeyLogEntry } from './keyLog'

/**
 * What the page and the encryption worker say to each other. Three secrets are in here: what a passkey gives to unlock
 * this device, the code of a new backup, and the proof of one message. There is no way to ask for chosen bytes to be
 * signed. This keeps mistakes in the page from reaching a key. It does not stop a script that runs in the page itself.
 */
export type ProblemCode =
  | 'locked'
  | 'not_added'
  | 'wrong_passkey'
  | 'elsewhere'
  | 'needs_log'
  | 'forked_log'
  /** The server shows another key log than this person's own browser saw when it made the backup. */
  | 'other_log'
  | 'not_in_room'
  | 'halted'
  | 'stale'
  | 'stranger'
  | 'keys_changed'
  | 'other_group'
  | 'unsafe_file'
  | 'wrong_code'
  | 'not_found'

export interface DeviceKey {
  user_id: string
  device_id: string
  public_key_hex: string
  revoked: boolean
}

export interface KeyLogPart {
  head_sequence: number
  head_hash: string
  items: (KeyLogEntry & { entry_hash: string })[]
}

export interface Envelope {
  id: string
  room_id: string
  seq: number
  kind: 'commit' | 'application'
  epoch: number
  sender_user_id: string
  sender_device_id: string
  wire: string
  attachment_ids: string[]
  commitment: string | null
  created_at: string
}

export interface ShownMessage {
  id: string
  seq: number
  room_id: string
  sender_user_id: string
  sender_device_id: string
  sent_at: string
  text: string
  files: string[]
  /** Why the message is not shown. Its text is then empty. */
  refused: string | null
}

export type DeviceState =
  | { kind: 'none' }
  | { kind: 'elsewhere' }
  | { kind: 'locked'; device_id: string; credential_id: Bytes; salt: Bytes }
  | { kind: 'ready'; device_id: string; public_key: Bytes; with_passkey: boolean }

export interface DraftDevice {
  device_id: string
  public_key: Bytes
  /** What a passkey signs to approve this device. */
  challenge: Bytes
  salt: Bytes
}

export interface NewMember {
  package: string
  device_id: string
  /** Whom this device is wanted for. The worker refuses a key that belongs to anybody else. */
  user_id: string
}

export interface Change {
  id: string
  wire: string
  group_info: string
  welcome: string | null
}

export interface OutgoingMessage {
  id: string
  wire: string
  commitment: string
  attachment_ids: string[]
}

/** `restored` when the server has something else at a place this device has read. */
export type RoomProblem = 'behind' | 'rolled_back' | 'restored' | 'needs_log' | 'removed' | 'not_in_room'

export interface Taken {
  last_seq: number
  epoch: number
  messages: ShownMessage[]
  problem: RoomProblem | null
}

/** A mark between messages. Who came and who left is read from the encryption's own state, not from the server's list of people. */
export interface RoomNote {
  seq: number
  at: string
  joined: string[]
  left: string[]
  added_device: string[]
  removed_device: string[]
  /** The server was put back to an earlier copy here. */
  restored: boolean
}

export interface MessagePage {
  messages: ShownMessage[]
  notes: RoomNote[]
  /** Where the page before this one ends, or null when this device has nothing earlier. */
  before_seq: number | null
  /** The last place in the room this device has read, whether or not a message is there. */
  last_seq: number
}

export interface RoomStanding {
  epoch: number
  last_seq: number
  halted: boolean
}

export interface SealedFile {
  handle: string
  ciphertext: Bytes
  sha256: string
}

export interface PersonKeys {
  user_id: string
  /** `changed` when a device was added since this person's keys were last looked at. */
  standing: 'none' | 'same' | 'changed'
  verified: boolean
  /** Their numbers were compared, and their keys have changed since. Nothing is written to them before somebody accepts that. */
  must_accept: boolean
}

export interface MessageProof {
  envelope_id: string
  franking_key: string
  message: {
    room_id: string
    epoch: number
    sender_user_id: string
    sender_device_id: string
    text: string
    attachments: { attachment_id: string; plaintext_sha256: string; ciphertext_sha256: string; file_key_b64: string; file_iv_b64: string }[]
  }
}

export interface Backup {
  kdf_profile: 'recovery_code_hkdf_v1' | 'argon2id_v1_19mib_t2_p1'
  salt: string
  nonce: string
  ciphertext: string
  key_commit_tag: string
}

export interface CallKeyRequest {
  room_id: string
  call_session_id: string
  /** The connection whose keys are wanted: every connection to a call has keys of its own. */
  rejoin_seq: number
  /** The room as the page shows it, as for a message: no key is given while anybody else could use it. */
  server_epoch: number
  people: string[]
  is_direct: boolean
}

/** What the worker that encrypts calls gets over the port. The page never sees one. */
export interface CallKeyMessage extends Pick<CallKeyRequest, 'room_id' | 'call_session_id' | 'rejoin_seq'> {
  kind: 'call_key'
  epoch: number
  own_leaf: number
  members: { leaf_index: number; user_id: string; device_id: string }[]
  key: CryptoKey
  sas: Bytes
}

/** Each entry is one kind of request: what goes in and what comes back. */
export interface ChatRequests {
  open: { in: { user_id: string; take_over: boolean }; out: DeviceState }
  draftDevice: { in: { user_id: string }; out: DraftDevice }
  keepDevice: { in: { passkey: { secret: Bytes; credential_id: Bytes } | null }; out: DeviceState }
  unlock: { in: { secret: Bytes }; out: DeviceState }
  forgetDevice: { in: null; out: null }
  /** Deletes the list of words that messages are searched by. */
  dropWords: { in: null; out: null }
  confirmDevice: { in: { device_id: string }; out: { signature: string } }
  makeKeyPackages: { in: { count: number; last_resort: boolean }; out: { packages: string[]; last_resort: string | null } }

  logPosition: { in: null; out: { sequence: number; forked: boolean } }
  /** `asked_after` is the last entry this device had when it asked. */
  followLog: { in: KeyLogPart & { asked_after: number }; out: { sequence: number } }
  /** Forgets the key log, but not whom this device knows or which devices were removed. Only for somebody who was told why the server shows another. */
  startLogAgain: { in: null; out: DeviceState }
  peopleKeys: { in: { user_ids: string[] }; out: PersonKeys[] }
  safetyNumber: { in: { user_id: string }; out: { groups: string[] } }
  /** `compared` is the number somebody just compared, and null when they take the keys as they are. */
  acceptKeys: { in: { user_id: string; compared: string[] | null }; out: null }

  startRoom: { in: null; out: { group_id: string; group_info: string } }
  nameRoom: { in: { group_id: string; room_id: string }; out: null }
  /** `group_id` is the group the server has for the room. An invitation could be to any other. */
  join: { in: { room_id: string; group_id: string; welcome: string }; out: { epoch: number; refresh_soon: boolean } }
  change: { in: { room_id: string; add: NewMember[]; remove: number[] }; out: Change }
  rejoin: { in: { room_id: string; group_info: string }; out: Change }
  dropChange: { in: { room_id: string }; out: null }
  standing: { in: { room_id: string }; out: RoomStanding | null }
  /** `asked_after` is the place the items were asked for from, and null for items that came unasked. */
  take: { in: { room_id: string; asked_after: number | null; items: Envelope[]; is_all: boolean }; out: Taken }

  /** Finds the last place that this device and a server put back to an earlier copy both have, and goes back to it. */
  retrace: { in: { room_id: string; items: Envelope[]; is_start: boolean }; out: { found: boolean } }

  /** `people` are those the page shows as being in the room. Nothing is written while anybody else could read it. */
  write: {
    in: { room_id: string; server_epoch: number; people: string[]; is_direct: boolean; text: string; files: { handle: string; attachment_id: string }[] }
    out: OutgoingMessage
  }
  dropMessage: { in: { room_id: string; id: string }; out: null }
  readMessages: { in: { room_id: string; before_seq: number | null; limit: number }; out: MessagePage }
  proveMessage: { in: { room_id: string; seq: number }; out: MessageProof }
  search: { in: { text: string }; out: ShownMessage[] }

  sealFile: { in: { bytes: Bytes }; out: SealedFile }
  openFile: { in: { room_id: string; seq: number; attachment_id: string; ciphertext: Bytes }; out: { type: SafeFileType; bytes: Bytes } }

  makeBackup: { in: null; out: { code: string; backup: Backup } }
  openBackup: { in: { code: string; backup: Backup }; out: { messages: number } }

  shareCallKey: { in: CallKeyRequest; out: null }
}

export type RequestName = keyof ChatRequests
export type Asked<N extends RequestName> = ChatRequests[N]['in']
export type Answered<N extends RequestName> = ChatRequests[N]['out']

export interface RequestMessage {
  id: number
  name: RequestName
  input: unknown
}

export type ReplyMessage =
  | { id: number; ok: true; output: unknown }
  | { id: number; ok: false; code: ProblemCode | null; message: string }
  /** Another tab took this device over, or the browser took the store away. */
  | { id: null; event: 'ended' }

/** Names the port that joins this worker to the one that encrypts calls. Whoever hands over the port chooses who holds its other end. */
export const BIND_CALL_MEDIA_PORT = 'bindCallMediaPort'
