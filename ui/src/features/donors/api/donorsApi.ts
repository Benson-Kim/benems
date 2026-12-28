import { apiBaseUrl } from '@/lib/apiMode'
import { createTransport, segment, withQuery } from '@/lib/records/transport'
import { createFileTransport } from '@/lib/records/fileTransport'
import type { ProgrammeKind } from '../model/words'
import type {
  CardInput,
  ChangeOptions,
  ConsentAnswer,
  ConsentInput,
  ConsentingAdult,
  EndedConsent,
  CursorPage,
  Donor,
  DonorInput,
  DonorOverview,
  FundedProgramme,
  Milestone,
  MilestoneInput,
  PolicyInput,
  ProgrammeChoice,
  ProgrammeInput,
  Snapshot,
  SnapshotPage,
  SponsorshipCard,
  SponsorshipOffer,
  SponsorshipPolicy,
  WriteOptions,
} from './types'

export const PAGE_SIZE = 25
const CHOICES = 100
const POLICIES = '/donors/named-sponsorship-policies'
const CONSENTS = '/portal/sponsorship-consents'

interface NamedRow {
  id: string
  name?: string
  title?: string
  label?: string
}

const CHOICE_LISTS: Record<ProgrammeKind, string> = {
  fund_pool: '/finance/pools',
  scholarship_cycle: '/scholarship-cycles',
  programme_event: '/events',
}

export function createDonorsApi(baseUrl: string) {
  const { read, create, change } = createTransport(baseUrl)
  const donor = (id: string) => `/donors/${segment(id)}`
  const snapshot = (donorId: string, id: string) => `${donor(donorId)}/impact-snapshots/${segment(id)}`
  const card = (donorId: string, id: string) => `${donor(donorId)}/sponsorship-cards/${segment(id)}`
  const page = <T>(path: string, cursor: string | null, signal?: AbortSignal) => read<CursorPage<T>>(withQuery(path, { limit: PAGE_SIZE, cursor }), signal)
  /** For a list to choose from, where a choice on a later page would otherwise be out of reach. */
  const everyPage = async <T>(path: string, signal?: AbortSignal) => {
    const found: T[] = []
    let cursor: string | null = null
    do {
      const next: CursorPage<T> = await read<CursorPage<T>>(withQuery(path, { limit: CHOICES, cursor }), signal)
      found.push(...next.items)
      cursor = next.next_cursor ?? null
    } while (cursor)
    return found
  }
  const items = async <T>(path: string, signal?: AbortSignal) => (await read<{ items: T[] }>(path, signal)).items

  return {
    listDonors: (cursor: string | null, signal?: AbortSignal) => page<Donor>('/donors', cursor, signal),
    getDonor: (id: string, signal?: AbortSignal) => read<Donor>(donor(id), signal),
    createDonor: (input: DonorInput, options: WriteOptions) => create<Donor>('/donors', input, options),
    updateDonor: (id: string, changes: Partial<DonorInput>, options: ChangeOptions) => change<Donor>('PATCH', donor(id), changes, options),
    archiveDonor: (id: string, reason: string, options: ChangeOptions) => change<Donor>('POST', `${donor(id)}/archive`, { reason }, options),
    setNamedSponsorship: (id: string, policyId: string | null, options: ChangeOptions) =>
      change<Donor>('POST', `${donor(id)}/named-sponsorship`, { policy_id: policyId }, options),

    listProgrammes: (id: string, signal?: AbortSignal) => items<FundedProgramme>(`${donor(id)}/funded-programmes`, signal),
    listChoices: async (kind: ProgrammeKind, signal?: AbortSignal): Promise<ProgrammeChoice[]> =>
      (await everyPage<NamedRow>(CHOICE_LISTS[kind], signal)).map(({ id, name, title, label }) => ({ id, name: name ?? title ?? label ?? id })),
    fundProgramme: (id: string, input: ProgrammeInput, options: WriteOptions) => create<FundedProgramme>(`${donor(id)}/funded-programmes`, input, options),
    endFunding: (id: string, programmeId: string, activeUntil: string, options: WriteOptions) =>
      create<FundedProgramme>(`${donor(id)}/funded-programmes/${segment(programmeId)}/end`, { active_until: activeUntil }, options),
    addMilestone: (id: string, programmeId: string, input: MilestoneInput, options: WriteOptions) =>
      create<Milestone>(`${donor(id)}/funded-programmes/${segment(programmeId)}/milestones`, input, options),
    reachMilestone: (id: string, milestoneId: string, reachedOn: string, options: WriteOptions) =>
      create<Milestone>(`${donor(id)}/milestones/${segment(milestoneId)}/reach`, { reached_on: reachedOn }, options),

    listSnapshots: (id: string, cursor: string | null, signal?: AbortSignal) =>
      read<SnapshotPage>(withQuery(`${donor(id)}/impact-snapshots`, { limit: PAGE_SIZE, cursor }), signal),
    prepareSnapshot: (id: string, programmeId: string, options: WriteOptions) =>
      create<Snapshot>(`${donor(id)}/impact-snapshots`, { funded_programme_id: programmeId }, options),
    publishSnapshot: (id: string, snapshotId: string, options: WriteOptions) => create<Snapshot>(`${snapshot(id, snapshotId)}/publish`, {}, options),
    discardSnapshot: (id: string, snapshotId: string, options: WriteOptions) => create<Snapshot>(`${snapshot(id, snapshotId)}/discard`, {}, options),

    listPolicies: (cursor: string | null, signal?: AbortSignal) => page<SponsorshipPolicy>(POLICIES, cursor, signal),
    listPoliciesInForce: async (signal?: AbortSignal) =>
      (await everyPage<SponsorshipPolicy>(POLICIES, signal)).filter(({ status }) => status === 'in_force'),
    proposePolicy: (input: PolicyInput, options: WriteOptions) => create<SponsorshipPolicy>(POLICIES, input, options),
    approvePolicy: (id: string, options: WriteOptions) => create<SponsorshipPolicy>(`${POLICIES}/${segment(id)}/approve`, {}, options),
    endPolicy: (id: string, options: WriteOptions) => create<SponsorshipPolicy>(`${POLICIES}/${segment(id)}/end`, {}, options),

    listConsentingAdults: (id: string, signal?: AbortSignal) => items<ConsentingAdult>(`${donor(id)}/consenting-adults`, signal),
    endConsent: (id: string, beneficiaryId: string, options: WriteOptions) =>
      create<EndedConsent>(`${donor(id)}/consenting-adults/${segment(beneficiaryId)}/end`, {}, options),
    listCards: (id: string, cursor: string | null, signal?: AbortSignal) => page<SponsorshipCard>(`${donor(id)}/sponsorship-cards`, cursor, signal),
    prepareCard: (id: string, input: CardInput, options: WriteOptions) => create<SponsorshipCard>(`${donor(id)}/sponsorship-cards`, input, options),
    approveCard: (id: string, cardId: string, options: WriteOptions) => create<SponsorshipCard>(`${card(id, cardId)}/approve`, {}, options),
    withdrawCard: (id: string, cardId: string, options: WriteOptions) => create<SponsorshipCard>(`${card(id, cardId)}/withdraw`, {}, options),

    getOverview: (signal?: AbortSignal) => read<DonorOverview>('/donor-portal/overview', signal),
    openReport: (id: string) => createFileTransport(baseUrl).open(id, 'report'),

    listOffers: (signal?: AbortSignal) => items<SponsorshipOffer>(CONSENTS, signal),
    grantConsent: (input: ConsentInput, options: WriteOptions) => create<ConsentAnswer>(CONSENTS, input, options),
    revokeConsent: (donorId: string, options: WriteOptions) => create<ConsentAnswer>(`${CONSENTS}/revoke`, { donor_id: donorId }, options),
  }
}

export const donorsApi = createDonorsApi(apiBaseUrl)
