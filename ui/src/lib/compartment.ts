import { rememberChosenAccess } from './chosenAccess'
import { UserFacingError } from './errors'
import { getSignedInUserSnapshot, subscribeSession, workUnderGrant } from './session'

/**
 * The grant this tab works under, and what must end when it moves to another. A committee's address decides it
 * first, then what this tab chose before, then the account's primary grant. Nothing is shared between tabs.
 */
let compartmentAbortController = new AbortController()
let lastEpoch = getSignedInUserSnapshot().sessionEpoch

subscribeSession(() => {
  const { sessionEpoch } = getSignedInUserSnapshot()
  if (sessionEpoch === lastEpoch) return
  lastEpoch = sessionEpoch
  const left = compartmentAbortController
  compartmentAbortController = new AbortController()
  left.abort()
})

/** Aborted once this tab signs out or moves to other access. Read it when a request starts, never later. */
export const compartmentSignal = (): AbortSignal => compartmentAbortController.signal

/** Works under another of the person's own grants from now on, in this tab only. The server still checks it on every request. */
export function switchTabCompartment(nextGrantId: string): void {
  const { activeGrantId, authenticated, grants, memberId } = getSignedInUserSnapshot()
  if (!authenticated || nextGrantId === activeGrantId) return
  const next = grants.find((grant) => grant.id === nextGrantId)
  if (!next) throw new UserFacingError('That access has ended. Choose another one.')
  if (!rememberChosenAccess(memberId, nextGrantId)) {
    throw new UserFacingError('This browser does not let the app keep your choice. Allow site data for this app, then try again.')
  }
  workUnderGrant(next)
}

/**
 * Keeps one live connection open under the grant in use: closed as soon as the tab leaves that access, then opened
 * again under the next. `open` returns how to close it. The result ends it for good.
 */
export function connectPerCompartment(open: (grantId: string) => () => void): () => void {
  let ended = false
  let close: (() => void) | null = null
  const connect = () => {
    const signal = compartmentSignal()
    const { activeGrantId, authenticated } = getSignedInUserSnapshot()
    if (!authenticated || activeGrantId === null || signal.aborted) return
    close = open(activeGrantId)
    signal.addEventListener('abort', reconnect, { once: true })
  }
  const disconnect = () => {
    close?.()
    close = null
  }
  const reconnect = () => {
    disconnect()
    if (!ended) connect()
  }
  // A sign-in after a sign-out aborts nothing that was open, so the session itself is watched too
  const stop = subscribeSession(() => {
    if (!ended && close === null) connect()
  })
  connect()
  return () => {
    ended = true
    stop()
    disconnect()
  }
}
