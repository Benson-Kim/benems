import { failureOf, wordsFor, type FailureWords } from '@/lib/records/failures'

export { isNoLongerOpen } from '@/lib/records/failures'

export const EVENT_WORDS = wordsFor('event')
export const TRIP_WORDS = wordsFor('mission trip')
export const VISIT_WORDS = wordsFor('school visit')
export const DAY_WORDS = wordsFor('retreat day')
export const SESSION_WORDS = wordsFor('session')
export const PARTICIPANT_WORDS = wordsFor('person’s place')
export const VOLUNTEER_WORDS = wordsFor('volunteer booking')
export const ITEM_WORDS = wordsFor('logistics item')
export const COUNT_WORDS = wordsFor('school count')
export const PACK_WORDS = wordsFor('operations pack')

export const loadFailure = (err: unknown, what: string, words: FailureWords) => failureOf(err, `${what} could not be loaded. Try again shortly.`, words).message
