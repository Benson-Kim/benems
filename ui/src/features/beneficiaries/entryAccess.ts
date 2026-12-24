import { isServerApiMode } from '@/lib/apiMode'
import type { SignedInUserSnapshot } from '@/lib/session'

const RECORD_OVERSEERS: ReadonlySet<string> = new Set(['System Admin', 'Leadership coordinator', 'Records steward'])

/** The server lets only the author, or a role that answers for the records, archive a note or an observation. */
export const mayArchiveEntry = (user: Pick<SignedInUserSnapshot, 'role' | 'accountId'>, entry: { authorId?: string }): boolean =>
  !isServerApiMode || RECORD_OVERSEERS.has(user.role) || (Boolean(entry.authorId) && entry.authorId === user.accountId)
