import { scopedQueryKey, type Viewer } from '@/lib/scopedQueryKey'

/** Cache keys of calls, rooted at the person and the access they were read under. */
export function callKeys(viewer: Viewer) {
  const under = (...parts: unknown[]) => scopedQueryKey(viewer, 'calls', ...parts)
  return {
    all: under(),
    room: (roomId: string) => under('room', roomId),
    call: (id: string) => under('call', id),
  }
}
