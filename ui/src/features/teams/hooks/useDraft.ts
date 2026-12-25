import { useDraft as useRecordDraft } from '@/components/records/useDraft'
import { draftWords } from '../model/drafts'

export function useDraft<R extends { version: number }, D extends object>(record: R | null, draftOf: (record: R | null) => D) {
  return useRecordDraft(record, draftOf, draftWords)
}
