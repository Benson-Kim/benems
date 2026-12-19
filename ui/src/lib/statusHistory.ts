import type { BeneficiaryStatus } from './beneficiaryStatus'

export interface StatusChange {
  id: string
  date: string
  from: BeneficiaryStatus | null
  to: BeneficiaryStatus
  staff: string
  note?: string
}

interface StatusSeed {
  date: string
  status: BeneficiaryStatus
  staff: string
  note?: string
}

const history: Readonly<Record<string, readonly StatusSeed[]>> = {
  'BEN-2025-000123': [{ date: '2025-01-13', status: 'Active', staff: 'Grace Wanjiku' }],
  'BEN-2025-000124': [{ date: '2025-01-14', status: 'Active', staff: 'Daniel Otieno' }],
  'BEN-2025-000131': [
    { date: '2025-01-20', status: 'Active', staff: 'Grace Wanjiku' },
    { date: '2025-03-02', status: 'Needs Follow-up', staff: 'Grace Wanjiku', note: 'Absent from school for two weeks.' },
  ],
  'BEN-2024-000087': [{ date: '2024-01-15', status: 'Active', staff: 'Esther Mwangi' }],
  'BEN-2024-000092': [
    { date: '2024-01-16', status: 'Active', staff: 'Daniel Otieno' },
    { date: '2025-01-28', status: 'On Hold', staff: 'Daniel Otieno', note: 'Support paused pending a fees agreement with the school.' },
  ],
  'BEN-2023-000045': [
    { date: '2023-01-16', status: 'Active', staff: 'Esther Mwangi' },
    { date: '2024-12-10', status: 'Graduated Secondary', staff: 'Esther Mwangi', note: 'Sat KCSE and completed secondary school.' },
  ],
  'BEN-2025-000140': [
    { date: '2025-03-17', status: 'Awaiting Placement', staff: 'Samuel Kiptoo', note: 'Enrolled while waiting for a Form 1 place.' },
  ],
  'BEN-2024-000101': [
    { date: '2024-01-22', status: 'Active', staff: 'Grace Wanjiku' },
    { date: '2025-02-14', status: 'Needs Follow-up', staff: 'Grace Wanjiku', note: 'Father out of work; fees top-up requested.' },
    { date: '2025-04-11', status: 'Active', staff: 'Grace Wanjiku', note: 'Household income restored; support continues as normal.' },
  ],
  'BEN-2023-000052': [
    { date: '2023-01-23', status: 'Active', staff: 'Samuel Kiptoo' },
    { date: '2025-02-20', status: 'Transferred', staff: 'Samuel Kiptoo', note: 'Moved to a school nearer home.' },
  ],
  'BEN-2024-000110': [{ date: '2024-01-29', status: 'Active', staff: 'Samuel Kiptoo' }],
  'BEN-2022-000018': [
    { date: '2022-01-17', status: 'Active', staff: 'Esther Mwangi' },
    { date: '2024-08-14', status: 'Inactive', staff: 'Esther Mwangi', note: 'Family moved away with no forwarding contact.' },
  ],
  'BEN-2025-000152': [
    { date: '2025-01-15', status: 'Active', staff: 'Daniel Otieno' },
    { date: '2025-04-01', status: 'Needs Follow-up', staff: 'Daniel Otieno', note: 'Guardian unreachable twice.' },
  ],
  'BEN-2024-000115': [{ date: '2024-01-24', status: 'Active', staff: 'Grace Wanjiku' }],
  'BEN-2025-000158': [{ date: '2025-02-03', status: 'Active', staff: 'Samuel Kiptoo' }],
}

export async function fetchStatusHistory(beneficiaryId: string): Promise<StatusChange[]> {
  const seeds = history[beneficiaryId] ?? []
  return seeds
    .map((seed, i) => ({
      id: `${beneficiaryId}-status-${i}`,
      date: seed.date,
      from: i === 0 ? null : seeds[i - 1].status,
      to: seed.status,
      staff: seed.staff,
      note: seed.note,
    }))
    .reverse()
}
