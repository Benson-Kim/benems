import type { LinkInput, MemberInput, MotionInput, WindowInput, WorkspaceInput } from '../api/types'

export const MAX_CODE = 32
export const MAX_SLUG = 64
export const MAX_NAME = 128
export const MAX_CHARTER = 2000
export const MAX_TITLE = 200
export const MAX_BODY = 8000
export const MAX_NOTE = 1000
export const MIN_QUORUM = 2
export const MAX_LINK_DAYS = 180

const CODE_RE = /^[A-Za-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)*$/
const ID_RE = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i

/** The address a committee's name suggests. */
export const slugOf = (name: string) =>
  name
    .toLowerCase()
    .normalize('NFKD')
    .replace(/\p{M}/gu, '')
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, MAX_SLUG)
    .replace(/-+$/, '')

/** Codes and addresses are plain, so what cannot be sent is said before it is. */
export function workspaceProblem(input: WorkspaceInput): string | null {
  if (!input.name.trim()) return 'Give the committee a name.'
  if (!CODE_RE.test(input.code.trim())) return 'Use letters, numbers and single hyphens for the code, starting with a letter.'
  if (!slugOf(input.slug) || slugOf(input.slug) !== input.slug) return 'Use small letters, numbers and single hyphens for the address.'
  if (input.quorum_count < MIN_QUORUM) return `At least ${MIN_QUORUM} people must vote.`
  if (input.governance_kind === 'working_group') {
    if (!input.parent_workspace_id) return 'Choose the committee this working group belongs to.'
    if (!input.mandate_valid_until) return 'Choose when the mandate of this working group ends.'
  }
  return null
}

export const memberProblem = ({ user_id }: MemberInput): string | null =>
  ID_RE.test(user_id.trim()) ? null : 'Enter the full account id of the person. An administrator can find it on the Access & roles page.'

export const motionProblem = ({ title }: MotionInput): string | null => (title.trim() ? null : 'Say what the committee should decide.')

export function linkProblem({ target_code, purpose, days, resource_id }: LinkInput): string | null {
  if (!resource_id) return 'Choose what to share.'
  if (!CODE_RE.test(target_code.trim())) return 'Enter the code of the other committee.'
  if (!purpose.trim()) return 'Say why the other committee needs it.'
  if (!Number.isInteger(days) || days < 1 || days > MAX_LINK_DAYS) return `Share it for 1 to ${MAX_LINK_DAYS} days.`
  return null
}

export function windowProblem({ title, starts_at, ends_at }: WindowInput): string | null {
  if (!title.trim()) return 'Say what the visit is for.'
  if (!starts_at || !ends_at) return 'Choose the day and both times.'
  return Date.parse(ends_at) > Date.parse(starts_at) ? null : 'The visit must end after it starts.'
}
