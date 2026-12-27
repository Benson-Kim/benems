import { scopedQueryKey, type Viewer } from '@/lib/scopedQueryKey'

/** Cache keys of conversations, rooted at the person and the access they were read under. */
export function chatKeys(viewer: Viewer) {
  const under = (...parts: unknown[]) => scopedQueryKey(viewer, 'chat', ...parts)
  return {
    all: under(),
    rooms: under('rooms'),
    room: (id: string) => under('room', id),
    following: (id: string) => under('following', id),
    messages: (roomId: string) => under('messages', roomId),
    trust: (userIds: readonly string[]) => under('trust', ...userIds),
    allTrust: under('trust'),
    safetyNumber: (userId: string) => under('safety-number', userId),
    found: (text: string) => under('found', text),
    devices: under('devices'),
    people: (search: string, beneficiaryId: string | null, onlyCleared: boolean) => under('people', search, beneficiaryId, onlyCleared),
    custodians: under('custodians'),
    allReports: under('reports'),
    reports: (status: string) => under('reports', 'list', status),
    report: (id: string) => under('reports', 'one', id),
    referrals: (reportId: string) => under('reports', 'referrals', reportId),
    policies: under('policies'),
  }
}
