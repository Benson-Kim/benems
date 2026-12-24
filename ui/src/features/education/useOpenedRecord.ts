import { useState } from 'react'
import { isServerApiMode } from '@/lib/apiMode'
import { findAcademicRecord } from '@/lib/educationStore'

/**
 * The academic record an open form is about. Correcting a term on the server retires its id, so the
 * form keeps the record it started from instead of losing what was typed. Give the component that
 * calls this a key naming the record, so another address starts again.
 */
export function useOpenedRecord(recordId: string | undefined, beneficiaryId: string | undefined) {
  const [opened] = useState(() => findAcademicRecord(recordId, beneficiaryId))
  return findAcademicRecord(recordId, beneficiaryId) ?? (isServerApiMode ? opened : null)
}
