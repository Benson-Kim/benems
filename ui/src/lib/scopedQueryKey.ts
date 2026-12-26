import { sessionIdentityKey, type SignedInUserSnapshot } from './session'

export type Viewer = Pick<SignedInUserSnapshot, 'memberId' | 'role' | 'scope' | 'activeGrantId' | 'authenticated' | 'mustEnrollMfa'>

/**
 * The key of a cached answer, rooted at who asked and under which access, so nothing read under one is found under
 * another. Every part after `domain` narrows it, as the query library expects.
 */
export const scopedQueryKey = (viewer: Viewer, domain: string, ...parts: readonly unknown[]) =>
  ['benems', sessionIdentityKey(viewer), viewer.activeGrantId ?? 'no-grant', domain, ...parts] as const
