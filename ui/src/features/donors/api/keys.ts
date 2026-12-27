import { scopedQueryKey, type Viewer } from '@/lib/scopedQueryKey'
import type { ProgrammeKind } from '../model/words'

/** Cache keys of donor records, rooted at the person and the access they were read under. */
export function donorsKeys(viewer: Viewer) {
  const under = (...parts: unknown[]) => scopedQueryKey(viewer, 'donors', ...parts)
  return {
    all: under(),
    list: under('list'),
    one: (id: string) => under('one', id),
    programmes: (id: string) => under('programmes', id),
    choices: (kind: ProgrammeKind) => under('choices', kind),
    snapshots: (id: string) => under('snapshots', id),
    adults: (id: string) => under('adults', id),
    cards: (id: string) => under('cards', id),
    policies: under('policies'),
    policiesInForce: under('policies', 'in force'),
    overview: under('overview'),
    offers: under('offers'),
  }
}
