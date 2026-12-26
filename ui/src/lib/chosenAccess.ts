/**
 * The grant a person chose to work under, kept for this tab so that a reload stays on it. Two tabs can
 * work under different grants. The server checks the grant on every request, so a stale or altered id opens nothing.
 * It is kept with the person it belongs to: a session can run out, and someone else sign in, without a sign-out here.
 */
const chosenAccessKey = 'benems.tab.activeGrantId'

export function chosenAccess(memberId: string): string | null {
  try {
    const [owner, grantId] = JSON.parse(sessionStorage.getItem(chosenAccessKey) ?? '[]') as unknown[]
    return owner === memberId && typeof grantId === 'string' ? grantId : null
  } catch {
    return null
  }
}

/** False when this browser refuses to keep it. */
export function rememberChosenAccess(memberId: string, grantId: string): boolean {
  try {
    sessionStorage.setItem(chosenAccessKey, JSON.stringify([memberId, grantId]))
    return true
  } catch {
    return false
  }
}

export function forgetChosenAccess(): void {
  try {
    sessionStorage.removeItem(chosenAccessKey)
  } catch {
    // Nothing could have been kept either.
  }
}
