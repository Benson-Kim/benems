import type { Confirmation } from '@/lib/records/types'
import type { ServerSchool } from './serverSchools'

/** What archiving or restoring a school does, whichever is next for it. */
export const confirmStep = ({ name, archived_at }: ServerSchool): Confirmation =>
  archived_at
    ? { title: `Restore ${name}?`, consequence: 'It is offered again for students and visits.', confirm: 'Restore' }
    : {
        title: `Archive ${name}?`,
        consequence: 'It is no longer offered for students and visits. Records that name it stay as they are, and people with access to it keep that access. Its current students have to move first.',
        confirm: 'Archive',
        needsReason: true,
      }
