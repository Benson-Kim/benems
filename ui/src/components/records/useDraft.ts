import { useState } from 'react'
import { changesOf, overlapOf, rebased, type DraftWords } from '@/lib/records/drafts'

interface Versioned {
  version: number
}

/**
 * What the person has typed, beside the record it started from. When somebody else changes the same record, the
 * typing is kept and saving waits until the person has seen what changed. A change that touches none of these
 * fields is followed by itself.
 */
export function useDraft<R extends Versioned, D extends object>(record: R | null, draftOf: (record: R | null) => D, words: DraftWords) {
  const [state, setState] = useState(() => ({ version: record?.version ?? 0, base: draftOf(record), draft: draftOf(record) }))
  const { base, draft } = state
  const isDirty = Object.keys(changesOf(base, draft)).length > 0
  const latest = record && record.version > state.version ? { version: record.version, base: draftOf(record) } : null
  const overlap = latest && isDirty ? overlapOf(base, draft, latest.base, words) : null
  const keepMine = () => latest && setState({ ...latest, draft: rebased(base, draft, latest.base, words.pairs) })
  if (latest && !overlap?.theirs.length) keepMine()
  return {
    draft,
    base,
    /** The version the draft was made from, for the save to name. */
    version: state.version,
    isDirty,
    set: (change: Partial<D>) => setState((current) => ({ ...current, draft: { ...current.draft, ...change } })),
    /** Set while somebody else's change is waiting to be seen. */
    overlap: overlap?.theirs.length ? overlap : null,
    keepMine,
    takeTheirs: () => latest && setState({ ...latest, draft: latest.base }),
  }
}

export type DraftForm = Pick<ReturnType<typeof useDraft<Versioned, object>>, 'overlap' | 'keepMine' | 'takeTheirs'>
