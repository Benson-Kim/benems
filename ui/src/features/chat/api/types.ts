import type { Backup, Envelope, KeyLogPart, MessageProof } from '../model/workerProtocol'

export type RoomKind = 'direct' | 'graduate_support' | 'safeguarded_beneficiary' | 'committee' | 'stakeholder'
export type Capacity = 'member' | 'beneficiary' | 'guardian' | 'supervisor'

export interface Device {
  id: string
  label: string
  public_key: string
  enrolled_at: string
  approved_by_passkey: boolean
  confirmed_by_device_id: string | null
  one_time_keys_left: number
  last_resort_used_at: string | null
  revoked_at: string | null
}

export interface NewDevice {
  id: string
  public_key: string
  label: string
  passkey: { credential_id: string; signature: string; authenticator_data: string; client_data: string } | null
}

export interface Welcome {
  id: string
  room_id: string
  epoch: number
  welcome: string
  created_at: string
}

export interface Person {
  user_id: string
  name: string
  capacity: Capacity
}

/** Someone who handles reports, so a concern can name them. */
export type Custodian = Omit<Person, 'capacity'>

export interface Participant extends Person {
  is_manager: boolean
  joined_at: string
}

export interface RoomSummary {
  id: string
  kind: RoomKind
  title: string
  beneficiary_id: string | null
  is_safeguarding: boolean
  /** A donor's own people are in the room or can be let in. */
  is_open_to_donors: boolean
  current_epoch: number
  last_seq: number
  last_read_seq: number
  is_manager: boolean
  /** Someone must be taken out of the encryption before anyone writes. */
  needs_removal: boolean
  /** Two vetted adults must be watching over the conversation first. */
  is_paused: boolean
  last_activity_at: string
  people: Participant[]
}

export interface RoomDevice {
  id: string
  user_id: string
  public_key: string
  approved_by_passkey: boolean
  confirmed_by_device_id: string | null
  is_revoked: boolean
}

export interface Room extends RoomSummary {
  group_id: string
  devices: RoomDevice[]
  leaves: { leaf_index: number; device_id: string }[]
  removals: { user_id: string; device_id: string | null }[]
}

export interface NewRoom {
  kind: RoomKind
  group_id: string
  group_info: string
  device_id: string
  title: string
  people: { user_id: string; capacity: Capacity }[]
  own_capacity: Capacity
  scope_id: string | null
  beneficiary_id: string | null
}

export interface ClaimedKey {
  device_id: string
  public_key: string
  package: string
  is_last_resort: boolean
}

export interface StoredBackup extends Backup {
  version: number
  updated_at: string
}

export interface NewReport {
  id: string
  room_id: string | null
  proof: MessageProof | null
  reported_user_id: string | null
  notes: string
}

export interface ReportReceipt {
  id: string
  message_was_proven: boolean
  /** Whether anyone the report cannot be about is able to handle it. */
  has_custodian: boolean
}

export type ReportStatus = 'open' | 'under_review' | 'closed'
export type ScanVerdict = 'pending_av_scan' | 'clean' | 'infected' | 'manifest_mismatch' | 'missing' | 'could_not_check'

export interface ReportSummary {
  id: string
  kind: 'message' | 'narrative_only'
  status: ReportStatus
  room_id: string | null
  reported_user_id: string | null
  beneficiary_id: string | null
  message_was_proven: boolean
  created_at: string
}

export interface Report extends ReportSummary {
  reporter_id: string
  reporter_name: string
  reported_name: string
  text: string
  notes: string
  outcome: string
  files: { id: string; verdict: ScanVerdict; size: number | null }[]
}

export type DecisionStatus = 'proposed' | 'approved' | 'rejected' | (string & {})

export interface Referral {
  id: string
  report_id: string
  recipient: string
  /** Files nobody could check go along, named as such. */
  takes_unscanned_files: boolean
  status: DecisionStatus
  proposed_by_id: string
  decided_by_id: string | null
  created_at: string
}

export type MinorPolicy = 'guardian_only' | 'two_adult_franked_e2ee' | 'two_adult_server_audited'

export interface ChannelPolicy {
  id: string
  choice: MinorPolicy
  assessment: string
  status: DecisionStatus
  proposed_by_id: string
  decided_by_id: string | null
  created_at: string
}

export type { Envelope, KeyLogPart }
