import type { OwnWorkspace } from '../api/types'

/**
 * The access that opens the committee at this address. Someone can hold more than one; the one in use stays, so
 * following a link inside a committee never changes it, and otherwise a seat comes before mere clearance. `picked`
 * is the one someone chose from their list.
 */
export function accessFor(own: readonly OwnWorkspace[], slug: string, activeGrantId: string | null, picked: string | null = null): OwnWorkspace | null {
  const here = own.filter((one) => one.slug === slug && !one.is_guest)
  const holding = (grantId: string | null) => here.find((one) => one.grant_id === grantId)
  return holding(picked) ?? holding(activeGrantId) ?? here.find((one) => one.office !== null) ?? here[0] ?? null
}

export const hrefOf = (slug: string, page = '') => `/w/${encodeURIComponent(slug)}${page ? `/${page}` : ''}`
