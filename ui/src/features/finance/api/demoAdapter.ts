import { isServerApiMode } from '@/lib/apiMode'
import { canReadBeneficiaryVia, eventContext } from '@/lib/authContext'
import { beneficiaryCode, beneficiaryStore } from '@/lib/beneficiaryList'
import { triggerDownload } from '@/lib/fileSave'
import * as budgets from '@/lib/eventBudgets'
import * as missions from '@/lib/missionAllocations'
import { registerMockReset } from '@/lib/mockStore'
import { assertAllowed, can, refusal, type Action } from '@/lib/permissions'
import { schoolNames } from '@/lib/schoolDirectory'
import { signedInUser } from '@/lib/session'
import { reasonProblem } from '../model/validation'
import { demoPools, payFromPool } from './demoPools'
import { archiveOf, check, once, opened, personNamed, refuse, requireStepUp } from './demoRules'
import type {
  Allocation,
  AllocationInput,
  AllocationRecipient,
  AllocationRecipientInput,
  BudgetLine,
  BudgetLineInput,
  ChangeOptions,
  FinanceApi,
  FinancialRecord,
  FinancialRecordInput,
  ReceiptFile,
  WholeList,
} from './types'

const whole = <T>(items: T[]): WholeList<T> => ({ items, isPartial: false })

const maySee = (eventId: string) => budgets.canSeeEventFinances(eventId)

function requireView(eventId: string) {
  if (!maySee(eventId)) refuse('permission_denied', refusal(signedInUser, 'finance.view', eventContext(eventId)) ?? 'You cannot open this event.')
}

const lineOf = (id: string, version?: number) => {
  const line = budgets.budgetLineStore.get(id)
  return opened(line, line !== null && maySee(line.eventId), version)
}
const recordOf = (id: string, version?: number) => {
  const record = budgets.financialRecordStore.get(id)
  return opened(record, record !== null && maySee(record.eventId), version)
}
const allocationOf = (id: string, version?: number) => {
  const allocation = missions.allocationStore.get(id)
  return opened(allocation, allocation !== null && maySee(allocation.eventId), version)
}

/** The permission is settled before the second factor is asked for, so nobody is asked in vain. */
function requireSensitive(action: Action, eventId: string) {
  assertAllowed(signedInUser, action, eventContext(eventId))
  requireStepUp()
}

// --- What is shown

const toLine = (l: budgets.BudgetLine): BudgetLine => ({
  ...archiveOf(l),
  event_id: l.eventId,
  category: l.category,
  description: l.description,
  currency: l.currency,
  planned_minor: l.plannedMinor,
})

const toRecord = (r: budgets.FinancialRecord): FinancialRecord => ({
  ...archiveOf(r),
  event_id: r.eventId,
  budget_line_id: r.lineId,
  kind: r.kind,
  description: r.description,
  counterparty: r.counterparty,
  reference: r.reference,
  currency: r.currency,
  amount_minor: r.amountMinor,
  occurred_on: r.occurredOn,
  receipt_document_id: r.receiptDocumentId ?? null,
})

const maySeeName = (student: { stage: string; id: string }, eventId: string) =>
  student.stage !== 'Secondary student' || can(signedInUser, 'allocation.edit', eventContext(eventId)) || canReadBeneficiaryVia(['Beneficiaries'], student.id)

function toRecipient(a: missions.MissionAllocation): AllocationRecipient {
  const student = a.beneficiaryId ? beneficiaryStore.get(a.beneficiaryId) : null
  const isWithheld = student !== null && !maySeeName(student, a.eventId)
  const names: Record<missions.RecipientKind, string | null> = {
    BENEFICIARY: (student && (isWithheld ? beneficiaryCode(student) : student.name)) ?? 'Beneficiary no longer on record',
    SCHOOL: a.schoolName,
    NEED: a.need,
  }
  return {
    kind: a.recipientKind,
    beneficiary_id: a.beneficiaryId,
    merged_into_id: null,
    school_id: a.schoolName,
    need_label: a.need ?? '',
    recipient_count: a.count,
    name: names[a.recipientKind] ?? '',
    code: student ? beneficiaryCode(student) : '',
    is_name_withheld: isWithheld,
  }
}

const statusOf = (a: missions.MissionAllocation): Allocation['status'] => {
  if (a.payment) return 'DISBURSED'
  return a.approval ? 'APPROVED' : 'DRAFT'
}

const stepOf = (step: missions.AllocationApproval) => ({ by: step.byId ? { id: step.byId, name: step.by } : personNamed(step.by), at: step.at })

const toAllocation = (a: missions.MissionAllocation): Allocation => ({
  ...archiveOf(a),
  event_id: a.eventId,
  budget_line_id: a.budgetLineId ?? null,
  recipient: toRecipient(a),
  support_kind: a.supportKind,
  description: a.description,
  currency: a.currency,
  amount_minor: a.amountMinor,
  status: statusOf(a),
  drafted_by: a.draftedBy.map(personNamed),
  approval: a.approval && stepOf(a.approval),
  withdrawn_approval: a.withdrawal && { ...stepOf(a.withdrawal), reason: a.withdrawal.reason },
  payment: a.payment ? { ...stepOf(a.payment), reference: a.payment.reference } : null,
})

// --- What is sent

const lineInput = (input: BudgetLineInput): budgets.LineInput => ({
  category: input.category,
  description: input.description,
  currency: input.currency,
  plannedMinor: input.planned_minor,
})

const recordInput = (input: FinancialRecordInput & { receipt_document_id?: string | null }): budgets.RecordInput => ({
  kind: input.kind,
  lineId: input.budget_line_id,
  description: input.description,
  counterparty: input.counterparty,
  reference: input.reference,
  currency: input.currency,
  amountMinor: input.amount_minor,
  occurredOn: input.occurred_on,
  receiptDocumentId: input.receipt_document_id ?? null,
})

const allocationTerms = (input: AllocationInput): missions.AllocationInput => ({
  recipientKind: input.recipient.kind,
  beneficiaryId: input.recipient.beneficiary_id,
  schoolName: input.recipient.school_id,
  need: input.recipient.need_label,
  count: input.recipient.recipient_count,
  supportKind: input.support_kind,
  description: input.description,
  currency: input.currency,
  amountMinor: input.amount_minor,
  budgetLineId: input.budget_line_id,
})

const recipientInput = ({ kind, beneficiary_id, school_id, need_label, recipient_count }: AllocationRecipient): AllocationRecipientInput => ({
  kind,
  beneficiary_id,
  school_id,
  need_label,
  recipient_count,
})

const inArchive = <T extends { archivedAt: string | null }>(rows: readonly T[], archived: boolean) => rows.filter((r) => Boolean(r.archivedAt) === archived)

// --- Receipts: kept in this tab only, because the demo has nowhere to store a file

interface DemoReceipt extends ReceiptFile {
  eventId: string
  content: Blob | null
}

const receipts = new Map<string, DemoReceipt>()
registerMockReset('financeReceipts', () => receipts.clear())

const shownReceipt = ({ id, file_name, status, refusal: refused }: DemoReceipt): ReceiptFile => ({ id, file_name, status, refusal: refused })

const receiptOf = (id: string) => receipts.get(id) ?? refuse('not_found', 'The demo keeps receipt files only until the page is reloaded.')

function requireCheckedReceipt(id: string, eventId: string) {
  const receipt = receiptOf(id)
  if (receipt.eventId !== eventId || receipt.status !== 'available') refuse('validation_failed', 'Choose a checked receipt from this event.')
}

const receiptApi: Pick<FinanceApi, 'addReceipt' | 'sendReceipt' | 'getReceipt' | 'openReceipt'> = {
  addReceipt: (eventId, file_name, { key }) =>
    once(key, async () => {
      assertAllowed(signedInUser, 'budget.edit', eventContext(eventId))
      const receipt: DemoReceipt = { id: `RC-${crypto.randomUUID()}`, eventId, file_name, status: 'awaiting_upload', refusal: null, content: null }
      receipts.set(receipt.id, receipt)
      return shownReceipt(receipt)
    }),
  sendReceipt: async (id, content) => {
    const receipt: DemoReceipt = { ...receiptOf(id), content, status: 'processing' }
    receipts.set(id, receipt)
    return shownReceipt(receipt)
  },
  getReceipt: async (id) => {
    const receipt = receiptOf(id)
    if (receipt.status === 'processing') receipts.set(id, { ...receipt, status: 'available' })
    return shownReceipt(receiptOf(id))
  },
  openReceipt: async (id) => {
    const { content, file_name } = receiptOf(id)
    if (content) triggerDownload(file_name, content)
  },
}

const deleteAs = (action: Action, key: string, eventId: string, remove: () => Promise<unknown>) =>
  once(key, async () => {
    requireSensitive(action, eventId)
    await remove()
  })

const changeAllocation = (action: Action, id: string, { key, version }: ChangeOptions, work: (stored: missions.MissionAllocation) => Promise<missions.MissionAllocation>) =>
  once(key, async () => {
    const stored = allocationOf(id, version)
    requireSensitive(action, stored.eventId)
    return toAllocation(await work(stored))
  })

/** The browser's own records, under the server's rules. The event pages read and remove the same ones. */
export const demoFinanceApi: FinanceApi = {
  keepsEvent: () => true,

  listLines: async (eventId, archived) => {
    requireView(eventId)
    return whole(inArchive((await budgets.fetchEventBudget(eventId)).lines, archived).map(toLine))
  },
  createLine: (eventId, input, { key }) => once(key, async () => toLine(await budgets.saveLine(eventId, lineInput(input)))),
  updateLine: (id, changes, { key, version }) =>
    once(key, async () => {
      const stored = lineOf(id, version)
      requireSensitive('budget.edit', stored.eventId)
      return toLine(await budgets.saveLine(stored.eventId, lineInput({ ...toLine(stored), ...changes }), stored))
    }),
  archiveLine: (id, reason, { key, version }) =>
    once(key, async () => {
      check(reasonProblem(reason))
      return toLine(await budgets.archiveLine(lineOf(id, version), reason))
    }),
  restoreLine: (id, { key, version }) => once(key, async () => toLine(await budgets.restoreLine(lineOf(id, version)))),
  deleteLine: async (id, { key, version }) => {
    const { eventId } = lineOf(id)
    return deleteAs('budget.delete', key, eventId, () => {
      if (missions.allocationsOf(eventId).some((a) => a.budgetLineId === id)) refuse('conflict', 'Allocations are still charged to this line. Move them first.')
      return budgets.deleteLine(lineOf(id, version))
    })
  },

  listRecords: async (eventId, archived) => {
    requireView(eventId)
    const { records } = await budgets.fetchEventBudget(eventId)
    return whole(
      inArchive(records, archived)
        .map(toRecord)
        .sort((a, b) => b.occurred_on.localeCompare(a.occurred_on)),
    )
  },
  createRecord: (eventId, input, { key }) => once(key, async () => toRecord(await budgets.saveRecord(eventId, recordInput(input)))),
  updateRecord: (id, changes, { key, version }) =>
    once(key, async () => {
      const stored = recordOf(id, version)
      if (changes.receipt_document_id) requireCheckedReceipt(changes.receipt_document_id, stored.eventId)
      return toRecord(await budgets.saveRecord(stored.eventId, recordInput({ ...toRecord(stored), ...changes }), stored))
    }),
  archiveRecord: (id, reason, { key, version }) =>
    once(key, async () => {
      check(reasonProblem(reason))
      return toRecord(await budgets.archiveRecord(recordOf(id, version), reason))
    }),
  restoreRecord: (id, { key, version }) => once(key, async () => toRecord(await budgets.restoreRecord(recordOf(id, version)))),
  ...receiptApi,

  listAllocations: async (eventId, archived) => {
    requireView(eventId)
    return whole(inArchive(await missions.fetchMissionAllocations(eventId), archived).map(toAllocation))
  },
  createAllocation: (eventId, input, { key }) => once(key, async () => toAllocation(await missions.saveAllocation(eventId, allocationTerms(input)))),
  updateAllocation: (id, changes, { key, version }) =>
    once(key, async () => {
      const stored = allocationOf(id, version)
      if (changes.recipient && changes.description === undefined) {
        refuse('validation_failed', 'Describe what this pays for again when you change who it is for.')
      }
      const now = toAllocation(stored)
      const next: AllocationInput = { ...now, recipient: recipientInput(now.recipient), ...changes }
      return toAllocation(await missions.saveAllocation(stored.eventId, allocationTerms(next), stored))
    }),
  approveAllocation: (id, options) => changeAllocation('allocation.approve', id, options, missions.approveAllocation),
  withdrawApproval: (id, reason, options) =>
    changeAllocation('allocation.withdrawApproval', id, options, (stored) => {
      check(reasonProblem(reason))
      return missions.withdrawApproval(stored, reason)
    }),
  disburseAllocation: (id, input, options) =>
    changeAllocation('allocation.disburse', id, options, (stored) =>
      missions.payAllocation(stored, input.reference, (allowed) => payFromPool(input.fund_pool_id, input.reference, allowed)),
    ),
  archiveAllocation: (id, reason, { key, version }) =>
    once(key, async () => {
      check(reasonProblem(reason))
      return toAllocation(await missions.archiveAllocation(allocationOf(id, version), reason))
    }),
  restoreAllocation: (id, { key, version }) => once(key, async () => toAllocation(await missions.restoreAllocation(allocationOf(id, version)))),
  deleteAllocation: async (id, { key, version }) =>
    deleteAs('allocation.delete', key, allocationOf(id).eventId, () => missions.deleteAllocation(allocationOf(id, version))),
  listStudentChoices: async (_eventId, search) => {
    const found = missions.allocationCandidates().filter((s) => s.name.toLowerCase().includes(search.trim().toLowerCase()))
    return { choices: found.map((s) => ({ id: s.id, name: s.name, detail: `${s.stage}, ${s.school}` })), isPartial: false }
  },
  listSchoolChoices: async () => ({ choices: schoolNames.map((name) => ({ id: name, name, detail: '' })), isPartial: false }),

  ...demoPools,
}

// Without a listener this tab would check a change against its own old copy and save over another tab's.
if (!isServerApiMode) {
  for (const store of [budgets.budgetLineStore, budgets.financialRecordStore, missions.allocationStore]) store.subscribe(() => undefined)
}
