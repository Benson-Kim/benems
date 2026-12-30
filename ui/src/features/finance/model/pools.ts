import { formatMoney } from '@/lib/money'
import type { FundPool } from '../api/types'

type Holding = Pick<FundPool, 'balance_minor' | 'encumbered_minor' | 'currency'>

/** Reserved money stays in the pool, but only what it was reserved for can use it. */
export const freeIn = ({ balance_minor, encumbered_minor }: Holding) => balance_minor - encumbered_minor

export const holdsText = (pool: Holding) =>
  `holds ${formatMoney(pool.balance_minor, pool.currency)}${pool.encumbered_minor > 0 ? `, ${formatMoney(freeIn(pool), pool.currency)} of it not reserved` : ''}`
