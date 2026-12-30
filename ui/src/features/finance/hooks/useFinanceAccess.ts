import { eventContext, organizationContext } from '@/lib/authContext'
import { can, type Action } from '@/lib/permissions'
import { isRetreatKind } from '@/lib/scopeKinds'
import { activeScopeKind, useSignedInUser } from '@/lib/session'
import { financeApi } from '../api/financeApi'

/** What the event pages offer this person. The server decides again on every change. */
export function useEventFinanceAccess(eventId: string) {
  const user = useSignedInUser()
  const place = activeScopeKind(user)
  // Access to one day or session of a retreat does not open the money of its whole event
  const isPartOfEvent = place !== undefined && isRetreatKind(place)
  const may = (action: Action) => !isPartOfEvent && can(user, action, eventContext(eventId))
  const keepsEvent = financeApi.keepsEvent(eventId)
  return {
    /** Who this person is on the records of who drafted, approved or paid. */
    personId: user.accountId || user.memberId,
    keepsEvent,
    canView: keepsEvent && may('finance.view'),
    canEditBudget: may('budget.edit'),
    canDeleteBudget: may('budget.delete'),
    canEdit: may('allocation.edit'),
    canApprove: may('allocation.approve'),
    canSendBack: may('allocation.withdrawApproval'),
    canArchive: may('allocation.archive'),
    canDelete: may('allocation.delete'),
    /** Paying names a pool, so it takes the right to see the pools too. */
    canPay: may('allocation.disburse') && can(user, 'finance.pool.view', organizationContext()),
  }
}

export function usePoolAccess() {
  const user = useSignedInUser()
  const may = (action: Action) => can(user, action, organizationContext())
  return {
    personId: user.accountId || user.memberId,
    canView: may('finance.pool.view'),
    canManage: may('finance.pool.manage'),
    canAsk: may('finance.pool.withdrawRequest'),
    canDecide: may('finance.pool.withdrawApprove'),
  }
}
