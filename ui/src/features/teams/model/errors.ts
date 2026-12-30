import { wordsFor } from '@/lib/records/failures'

export { failureOf, isNoLongerOpen } from '@/lib/records/failures'

export const MEMBER_WORDS = wordsFor('team member')
/** The account is looked for as well, and it is the one more easily mistyped. */
export const LINK_WORDS = { ...MEMBER_WORDS, closed: 'No account has this id, or this team member is no longer open to you. Check the id.' }
export const DUTY_WORDS = wordsFor('duty')
export const TASK_WORDS = wordsFor('task')
