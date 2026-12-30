import type { ChangeOptions, CursorPage, WriteOptions } from '@/lib/records/types'
import type {
  AccessMode,
  Choice,
  GovernanceKind,
  LinkState,
  MotionCategory,
  MotionStatus,
  Office,
  ResourceType,
  SensitivityTier,
  Threshold,
  WindowState,
} from '../model/words'

export type { ChangeOptions, CursorPage, WriteOptions }

/** A committee this person can open, and the grant that opens it. */
export interface OwnWorkspace {
  grant_id: string
  role: string
  workspace_id: string
  code: string
  slug: string
  name: string
  governance_kind: GovernanceKind
  is_safeguarding_compartment: boolean
  /** Null for someone who may open the committee without a seat on it. */
  office: Office | null
  voting_member: boolean
  is_guest: boolean
  valid_until: string | null
  /** Set once the committee is closed. Its records stay readable. */
  archived_at: string | null
}

export interface Workspace {
  id: string
  version: number
  code: string
  slug: string
  name: string
  governance_kind: GovernanceKind
  parent_workspace_id: string | null
  charter_summary: string
  quorum_count: number
  requires_dual_control_finance: boolean
  is_safeguarding_compartment: boolean
  default_sensitivity_tier: SensitivityTier
  mandate_valid_until: string | null
  archived_at: string | null
  archive_reason: string
  created_at: string
  updated_at: string
}

export interface WorkspaceInput {
  code: string
  slug: string
  name: string
  governance_kind: GovernanceKind
  parent_workspace_id: string | null
  charter_summary: string
  quorum_count: number
  requires_dual_control_finance: boolean
  is_safeguarding_compartment: boolean
  mandate_valid_until: string | null
}

export interface Member {
  id: string
  workspace_id: string
  user_id: string
  /** Null where this person may not see the names of ordinary members. */
  name: string | null
  office: Office
  role: string
  voting_member: boolean
  valid_until: string | null
  created_at: string
  ended_at: string | null
}

export interface Roster {
  items: Member[]
  others_with_access: number
}

export interface MemberInput {
  user_id: string
  office: Office
  valid_until: string | null
  note: string
}

export interface Motion {
  id: string
  version: number
  workspace_id: string
  title: string
  body: string
  category: MotionCategory
  threshold: Threshold
  status: MotionStatus
  tally: { in_favour: number; against: number; abstained: number }
  /** Shown by another committee, so who took part is left out. */
  is_shared: boolean
  moved_by_id: string | null
  moved_by_name: string | null
  finalized_by_name: string | null
  finalized_at: string | null
  own_choice: Choice | null
  recused_ids: string[]
  created_at: string
}

export interface MotionInput {
  title: string
  body: string
  category: MotionCategory
  threshold: Threshold
}

export interface Recusal {
  id: string
  motion_id: string
}

export interface SchoolWindow {
  id: string
  version: number
  workspace_id: string
  school_id: string
  title: string
  note: string
  starts_at: string
  ends_at: string
  state: WindowState
}

export interface WindowInput {
  workspace_id: string
  title: string
  note: string
  starts_at: string
  ends_at: string
}

/** The committee and the school of a visit stay as they are. */
export type WindowChanges = Partial<Omit<WindowInput, 'workspace_id'> & { state: WindowState }>

export interface BusySlot {
  starts_at: string
  ends_at: string
}

export interface SchoolCalendar {
  items: SchoolWindow[]
  /** When the school is busy with others, who are not named. */
  busy: BusySlot[]
}

export interface Period {
  starts_at: string
  ends_at: string
}

export interface SchoolChoices {
  items: { id: string; name: string }[]
  has_more: boolean
}

export interface CollaborationLink {
  id: string
  version: number
  link_type: 'resource' | 'joint_channel'
  source_committee_id: string
  source_name: string
  target_committee_id: string
  target_name: string
  resource_type: ResourceType | null
  resource_id: string | null
  purpose: string
  status: LinkState
  proposed_by_id: string
  approved_by_source_id: string | null
  accepted_by_target_id: string | null
  expires_at: string
  revoked_at: string | null
  revocation_reason: string
  motion: Motion | null
  window: SchoolWindow | null
  created_at: string
}

export interface LinkInput {
  source_committee_id: string
  target_code: string
  link_type: 'resource'
  resource_type: ResourceType
  resource_id: string
  purpose: string
  days: number
}

export interface PinnedRecord {
  id: string
  workspace_name: string
  access_mode: AccessMode
  valid_until: string | null
  motion: Motion | null
  window: SchoolWindow | null
}

export interface WorkspacesApi {
  listOwn(signal?: AbortSignal): Promise<OwnWorkspace[]>
  listWorkspaces(cursor: string | null, signal?: AbortSignal): Promise<CursorPage<Workspace>>
  getWorkspace(id: string, signal?: AbortSignal): Promise<Workspace>
  createWorkspace(input: WorkspaceInput, options: WriteOptions): Promise<Workspace>
  archiveWorkspace(id: string, reason: string, options: ChangeOptions): Promise<Workspace>
  getRoster(id: string, signal?: AbortSignal): Promise<Roster>
  appoint(id: string, input: MemberInput, options: WriteOptions): Promise<Member>
  removeMember(member: Member, note: string, options: WriteOptions): Promise<Member>
  listMotions(id: string, cursor: string | null, signal?: AbortSignal): Promise<CursorPage<Motion>>
  createMotion(id: string, input: MotionInput, options: WriteOptions): Promise<Motion>
  vote(motion: Motion, choice: Choice, options: WriteOptions): Promise<Motion>
  closeMotion(motion: Motion, outcome: 'decide' | 'withdraw', options: ChangeOptions): Promise<Motion>
  standAside(motion: Motion, reason: string, options: WriteOptions): Promise<Recusal>
  listLinks(cursor: string | null, signal?: AbortSignal): Promise<CursorPage<CollaborationLink>>
  proposeLink(input: LinkInput, options: WriteOptions): Promise<CollaborationLink>
  approveSource(id: string, options: ChangeOptions): Promise<CollaborationLink>
  acceptTarget(id: string, options: ChangeOptions): Promise<CollaborationLink>
  revokeLink(id: string, reason: string, options: ChangeOptions): Promise<CollaborationLink>
  listPinnedRecords(signal?: AbortSignal): Promise<PinnedRecord[]>
  listSchools(search: string, signal?: AbortSignal): Promise<SchoolChoices>
  getCalendar(schoolId: string, period: Period, signal?: AbortSignal): Promise<SchoolCalendar>
  getWindow(id: string, signal?: AbortSignal): Promise<SchoolWindow>
  planWindow(schoolId: string, input: WindowInput, options: WriteOptions): Promise<SchoolWindow>
  changeWindow(id: string, changes: WindowChanges, options: ChangeOptions): Promise<SchoolWindow>
}
