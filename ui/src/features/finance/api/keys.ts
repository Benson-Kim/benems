/**
 * Cache keys for one sign-in. The session is part of every key, so an answer that arrives after a change of
 * person is never shown to the next one.
 */
export function financeKeys(session: number) {
  const all = ['finance', session] as const
  const event = (id: string) => [...all, 'event', id] as const
  const pools = [...all, 'pools'] as const
  const ledger = [...all, 'ledger'] as const
  return {
    all,
    event,
    lines: (eventId: string, archived: boolean) => [...event(eventId), 'lines', archived] as const,
    records: (eventId: string, archived: boolean) => [...event(eventId), 'records', archived] as const,
    allocations: (eventId: string, archived: boolean) => [...event(eventId), 'allocations', archived] as const,
    pools,
    poolList: (archived: boolean) => [...pools, 'list', archived] as const,
    movements: (poolId: string) => [...pools, 'movements', poolId] as const,
    refunds: (poolId: string) => [...pools, 'refunds', poolId] as const,
    withdrawals: (poolId: string) => [...pools, 'withdrawals', poolId] as const,
    // Under the pools, because a settled transfer changes what they hold and a payment changes the lots.
    rates: [...pools, 'rates'] as const,
    latestRate: (base: string, quote: string) => [...pools, 'latest-rate', base, quote] as const,
    transfers: [...pools, 'transfers'] as const,
    lots: (poolId: string) => [...pools, 'lots', poolId] as const,
    ledger,
    accounts: [...ledger, 'accounts'] as const,
    fiscalYears: [...ledger, 'years'] as const,
    vouchers: [...ledger, 'vouchers'] as const,
    entries: [...ledger, 'entries'] as const,
    entry: (id: string) => [...ledger, 'entry', id] as const,
    trialBalance: (asOf: string) => [...ledger, 'trial-balance', asOf] as const,
    students: (search: string) => [...all, 'students', search] as const,
    schools: [...all, 'schools'] as const,
  }
}

export type FinanceKeys = ReturnType<typeof financeKeys>
