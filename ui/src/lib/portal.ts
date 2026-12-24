import { useCallback, useEffect, useMemo, useSyncExternalStore } from 'react'
import { useQuery } from '@tanstack/react-query'
import { fetchOwnRecord, fetchServerGraduates } from '@/features/beneficiaries/serverBeneficiaries'
import { linkedOwnGraduate, ownGraduateIdOf, subscribeOwnGraduate, type OwnGraduate } from '@/features/portal/ownGraduate'
import { isServerApiMode } from './apiMode'
import { beneficiaryStore, graduateBeneficiaries } from './beneficiaryList'
import { registerMockReset } from './mockStore'
import { UserFacingError, errorText } from './errors'
import { assertAllowed, assertGrantLive, can, isSchoolInActorScope, type Action, type Actor, type AuthorizationContext } from './permissions'
import { signedInUser, subscribeSession, useSignedInUser } from './session'
import { teamMemberStore } from './teamMembers'

export interface PortalGraduate {
  id: string
  name: string
}

const emptyGraduates: PortalGraduate[] = []

interface PreviewSelection {
  readonly memberId: string
  readonly canPreview: boolean
  readonly selectedId: string
}

const emptyPreviewSelection: PreviewSelection = Object.freeze({ memberId: '', canPreview: false, selectedId: '' })
let previewSelection: PreviewSelection = emptyPreviewSelection
const previewListeners = new Set<() => void>()

function notifyPreviewListeners() {
  for (const listener of [...previewListeners]) listener()
}

export function resetPortalPreviewSelection() {
  if (previewSelection === emptyPreviewSelection) return
  previewSelection = emptyPreviewSelection
  notifyPreviewListeners()
}

function clearPortalPreviewSelectionIf(expectedId: string) {
  if (!expectedId || previewSelection.selectedId !== expectedId) return
  previewSelection = emptyPreviewSelection
  notifyPreviewListeners()
}

function setPortalPreviewSelection(memberId: string, canPreview: boolean, nextId: string) {
  if (!canPreview) return
  const trimmed = typeof nextId === 'string' ? nextId.trim() : ''
  if (!trimmed) {
    resetPortalPreviewSelection()
    return
  }
  if (!canOpenPortalOf(trimmed)) return
  if (
    previewSelection.memberId === memberId &&
    previewSelection.canPreview === canPreview &&
    previewSelection.selectedId === trimmed
  ) {
    return
  }
  previewSelection = Object.freeze({ memberId, canPreview, selectedId: trimmed })
  notifyPreviewListeners()
}

subscribeSession(() => {
  resetPortalPreviewSelection()
})
registerMockReset('portalPreview', resetPortalPreviewSelection)

function subscribePreviewSelection(listener: () => void) {
  previewListeners.add(listener)
  return () => {
    previewListeners.delete(listener)
  }
}

function getPreviewSelectionSnapshot(): PreviewSelection {
  return previewSelection
}

export const portalGraduates = (): PortalGraduate[] => {
  const seen = new Set<string>()
  const result: PortalGraduate[] = []
  for (const b of graduateBeneficiaries()) {
    if (b.archivedAt) continue
    const id = typeof b.id === 'string' ? b.id.trim() : ''
    if (!id || seen.has(id)) continue
    seen.add(id)
    const name = typeof b.name === 'string' ? b.name.trim() : ''
    result.push({ id, name: name || id })
  }
  const own = linkedOwnGraduate()
  if (own && !seen.has(own.id)) result.push({ id: own.id, name: own.name || own.id })
  return result
}

export const isPortalGraduate = (graduateId: string) => {
  const targetId = typeof graduateId === 'string' ? graduateId.trim() : ''
  return Boolean(targetId) && portalGraduates().some((g) => g.id === targetId)
}

let cachedSource: readonly unknown[] | null = null
let cachedOwn: OwnGraduate | null = null
let cachedGraduates: PortalGraduate[] = []

function graduatesEqual(a: readonly PortalGraduate[], b: readonly PortalGraduate[]): boolean {
  return a.length === b.length && a.every((g, i) => g.id === b[i].id && g.name === b[i].name)
}

function getPortalGraduatesSnapshot(): PortalGraduate[] {
  const current = beneficiaryStore.list()
  const own = linkedOwnGraduate()
  if (current !== cachedSource || own !== cachedOwn) {
    cachedSource = current
    cachedOwn = own
    const next = portalGraduates()
    if (!graduatesEqual(cachedGraduates, next)) {
      cachedGraduates = next
    }
  }
  return cachedGraduates
}

function subscribePortalGraduates(listener: () => void) {
  const stops = [beneficiaryStore.subscribe(listener), subscribeOwnGraduate(listener)]
  return () => stops.forEach((stop) => stop())
}

export function usePortalGraduates(): PortalGraduate[] {
  return useSyncExternalStore(subscribePortalGraduates, getPortalGraduatesSnapshot, getPortalGraduatesSnapshot)
}

/** Staff may preview a graduate's portal only for a portal graduate whose school is in their scope. */
export function canPreviewGraduate(graduateId: string, actor: Actor = signedInUser): boolean {
  const targetId = typeof graduateId === 'string' ? graduateId.trim() : ''
  if (!targetId || !isPortalGraduate(targetId) || !can(actor, 'portal.preview')) return false
  return isSchoolInActorScope(actor, beneficiaryStore.get(targetId)?.school ?? '')
}

/** A person's own record is theirs to open wherever its school is. */
function canOpenPortalOf(graduateId: string, actor: Actor = signedInUser): boolean {
  if (canPreviewGraduate(graduateId, actor)) return true
  // Someone who is not a known member has no record of their own.
  if (!actor.memberId) return false
  return isPortalGraduate(graduateId) && ownGraduateIdOf(actor.memberId) === graduateId
}

export function assertPortalGraduateAccess(graduateId: string) {
  const targetId = typeof graduateId === 'string' ? graduateId.trim() : ''
  if (!targetId) {
    throw new UserFacingError('Choose an active graduate profile first.')
  }
  assertGrantLive(signedInUser)
  if (canPreviewGraduate(targetId)) return
  const ownGraduateId = ownGraduateIdOf(signedInUser.memberId)
  if (!ownGraduateId || ownGraduateId !== targetId || !isPortalGraduate(ownGraduateId)) {
    throw new UserFacingError('You can only access your own graduate portal records.')
  }
}

/** Active team member linked to a graduate profile: the owner of that graduate's self-service records. */
export function portalOwnerMemberId(graduateId: string): string {
  const targetId = typeof graduateId === 'string' ? graduateId.trim() : ''
  if (!targetId) return ''
  if (isServerApiMode) return targetId === ownGraduateIdOf(signedInUser.memberId) ? signedInUser.memberId : ''
  const owner = teamMemberStore
    .list()
    .find((m) => !m.archivedAt && typeof m.graduateId === 'string' && m.graduateId.trim() === targetId)
  return owner?.id ?? ''
}

export type PortalWriteAction = Extract<
  Action,
  'portal.survey.submit' | 'portal.transcript.upload' | 'portal.message.manage' | 'portal.application.manage'
>

/** Authorization context for a graduate's self-service record: bound to its owner, never to a previewer. */
export function portalWriteContext(graduateId: string): AuthorizationContext {
  return { ownerMemberId: portalOwnerMemberId(graduateId), grantExpiresAt: signedInUser.grantExpiresAt }
}

/**
 * Self-service writes: only the graduate who owns the record may change it. Staff previewing the portal
 * (portal.preview) can read it but every write is refused.
 */
export function assertPortalGraduateWrite(graduateId: string, action: PortalWriteAction) {
  assertPortalGraduateAccess(graduateId)
  const targetId = graduateId.trim()
  const ownGraduateId = ownGraduateIdOf(signedInUser.memberId)
  if (!ownGraduateId || ownGraduateId !== targetId) {
    throw new UserFacingError('Portal preview is read-only. Only the graduate can change their own records.')
  }
  assertAllowed(signedInUser, action, portalWriteContext(targetId))
}

export function useOwnGraduateId(memberId: string): string {
  const getOwnGraduateId = useCallback(() => ownGraduateIdOf(memberId), [memberId])
  const rawId = useSyncExternalStore(subscribeOwnGraduate, getOwnGraduateId, getOwnGraduateId)
  const graduates = usePortalGraduates()
  return rawId && graduates.some((g) => g.id === rawId) ? rawId : ''
}

export function resolvePortalGraduateId({
  canPreview,
  graduates,
  ownGraduateId,
  selectedId,
}: {
  canPreview: boolean
  graduates: readonly PortalGraduate[]
  ownGraduateId: string
  selectedId: string
}): string {
  const own = typeof ownGraduateId === 'string' ? ownGraduateId.trim() : ''
  const selected = typeof selectedId === 'string' ? selectedId.trim() : ''
  const ownValid = own && graduates.some((g) => g.id === own) ? own : ''
  const defaultId = canPreview ? (ownValid || graduates[0]?.id || '') : ownValid
  return canPreview && selected && graduates.some((g) => g.id === selected) ? selected : defaultId
}

export const noPortalGraduateMessage = (canPreview: boolean) =>
  canPreview
    ? 'There are no active graduate profiles to preview yet.'
    : 'Your account is not linked to a graduate profile yet.'

/** Brings the graduates staff may preview from the server into the store the portal reads. */
function usePreviewGraduates(canPreview: boolean) {
  return useQuery({
    queryKey: ['portal-graduates'],
    queryFn: async ({ signal }) => {
      beneficiaryStore.remember(await fetchServerGraduates(signal))
      return true
    },
    enabled: isServerApiMode && canPreview,
  })
}

/** Staff may be graduates too, and the staff's records never include a person's own. */
function useOwnRecord(canPreview: boolean) {
  return useQuery({
    queryKey: ['own-graduate'],
    queryFn: async ({ signal }) => {
      await fetchOwnRecord(signal)
      return true
    },
    enabled: isServerApiMode && canPreview,
  })
}

export function usePortalGraduateState() {
  const user = useSignedInUser()
  const canPreview = can(user, 'portal.preview')
  const { isLoading, error } = usePreviewGraduates(canPreview)
  const { isLoading: ownLoading } = useOwnRecord(canPreview)
  const allGraduates = usePortalGraduates()
  const previewable = useMemo(
    () => (canPreview ? allGraduates.filter((g) => canOpenPortalOf(g.id, user)) : emptyGraduates),
    [canPreview, allGraduates, user],
  )
  const graduates = canPreview ? previewable : allGraduates
  const selection = useSyncExternalStore(subscribePreviewSelection, getPreviewSelectionSnapshot, getPreviewSelectionSnapshot)
  const selectedId =
    selection.memberId === user.memberId && selection.canPreview === canPreview ? selection.selectedId : ''
  const selectedMissing = selectedId !== '' && !graduates.some((g) => g.id === selectedId)

  useEffect(() => {
    if (selectedMissing) clearPortalPreviewSelectionIf(selectedId)
  }, [selectedMissing, selectedId])

  const ownGraduateId = useOwnGraduateId(user.memberId)
  const resolvedId = resolvePortalGraduateId({ canPreview, graduates, ownGraduateId, selectedId })
  // Opening someone else's record while the person's own is on its way would be a needless read of it.
  const graduateId = ownLoading && !selectedId ? '' : resolvedId
  const setGraduateId = useCallback(
    (next: string) => {
      setPortalPreviewSelection(user.memberId, canPreview, next)
    },
    [user.memberId, canPreview],
  )
  return {
    graduates: previewable,
    graduateId,
    setGraduateId,
    canPreview,
    /** What to show when there is no graduate to open. */
    emptyMessage: isLoading || ownLoading
      ? 'Loading graduate profiles…'
      : error
        ? errorText(error, 'The graduate profiles could not be loaded. Try again shortly.')
        : noPortalGraduateMessage(canPreview),
  }
}
