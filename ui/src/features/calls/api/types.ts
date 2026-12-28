export type MeetingKind = 'direct_1to1' | 'committee_meeting' | 'school_liaison' | 'donor_briefing' | 'safeguarded_minor' | 'board_governance'
export type CallState = 'scheduled' | 'ringing' | 'live' | 'safeguarding_paused' | 'ended'
export type EncryptionMode = 'sframe_e2ee' | 'board_governance_recorded'
export type CallRole = 'host' | 'co_host' | 'supervisor' | 'participant' | 'guest'
export type PersonState = 'waiting_room' | 'waiting_for_supervisors' | 'admitted' | 'connected' | 'left' | 'kicked' | 'evicted'
export type EndedReason =
  | 'ended_by_host'
  | 'everyone_left'
  | 'not_answered'
  | 'chaperone_minimum_lost'
  | 'media_server_unreachable'
  | 'removal_failed'
  | 'cancelled'
export type ConsentAction = 'GRANTED' | 'WITHDRAWN'
export type RecordingStatus = 'off' | 'starting' | 'running' | 'stopped'

export interface CallSummary {
  id: string
  room_id: string
  kind: MeetingKind
  state: CallState
  topic: string
  created_by: string
  scheduled_for: string | null
  started_at: string | null
  is_recorded: boolean
}

export interface CallPerson {
  id: string
  user_id: string
  name: string
  device_id: string
  /** The device's place in the encryption as the server has it. */
  leaf_index: number | null
  role: CallRole
  state: PersonState
  hand_raised: boolean
  is_muted_by_host: boolean
  is_on_stage: boolean
  joined_at: string
}

export interface Recording {
  status: RecordingStatus
  officers_agreed: number
  officers_needed: number
  own_answer: ConsentAction | null
  waiting_for: number
}

export interface RoomCallList {
  items: CallSummary[]
  /** False when no call can be started or planned in the conversation. */
  takes_calls: boolean
}

export interface Call extends CallSummary {
  version: number
  encryption_mode: EncryptionMode
  is_locked: boolean
  waiting_room_enabled: boolean
  camera_allowed: boolean
  screen_share_allowed: boolean
  stage_mode: boolean
  required_min_mls_epoch: number
  paused_until: string | null
  ended_at: string | null
  ended_reason: EndedReason | null
  me: CallPerson | null
  people: CallPerson[]
  recording: Recording | null
}

export interface NewCall {
  id: string
  room_id: string
  device_id: string
  kind?: MeetingKind
  topic: string
  scheduled_for?: string
  waiting_room: boolean
  recorded: boolean
}

export type CallChanges = Partial<Pick<Call, 'is_locked' | 'waiting_room_enabled' | 'camera_allowed' | 'screen_share_allowed' | 'stage_mode'>>

export type PersonChange = { is_muted_by_host: boolean } | { is_on_stage: boolean } | { is_co_host: boolean }

export interface JoinToken {
  url: string
  token: string
  expires_at: string
  epoch: number
  rejoin_seq: number
  leaf_index: number
  is_audio_only: boolean
}

export interface ConsentAnswer {
  action: ConsentAction
  policy_version_code: string
  client_attestation_sha256: string
}
