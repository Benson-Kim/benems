import { useState } from 'react'
import type { Ref } from '../api/types'

/**
 * The row a form was opened on, beside that row as the list has it now. What was typed stays until the person
 * has chosen between it and what somebody else saved.
 */
export function useStartedFrom<R extends Ref>(isNew: boolean, latest: R | null) {
  const [base, setBase] = useState(latest)
  return {
    base,
    /** Somebody else's newer save. */
    newer: base && latest && latest.version > base.version ? latest : null,
    /** The row left the list: archived, removed, or closed to this person. */
    isGone: !isNew && latest === null,
    follow: () => setBase(latest),
  }
}
