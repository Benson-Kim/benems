export const TOO_MUCH_LOSS = 0.08
const DOWN_AFTER_MS = 4000
const UP_AFTER_MS = 15_000

/**
 * Decides when only sound is worth sending. Going down is quick and coming back slow, so a line that is just good
 * enough does not switch back and forth.
 */
export function soundOnlyRule() {
  let isSoundOnly = false
  let since: number | null = null
  return (loss: number, now: number): boolean => {
    const isAgainst = isSoundOnly ? loss <= TOO_MUCH_LOSS : loss > TOO_MUCH_LOSS
    if (!isAgainst) since = null
    else {
      since ??= now
      if (now - since >= (isSoundOnly ? UP_AFTER_MS : DOWN_AFTER_MS)) {
        isSoundOnly = !isSoundOnly
        since = null
      }
    }
    return isSoundOnly
  }
}

/** The parts of the browser's connection reports that are read here. */
interface Stat {
  id: string
  type: string
  fractionLost?: number
  packetsLost?: number
  packetsReceived?: number
}

/** The share of packets that got lost since the last look, in whichever direction is worse. */
export function lossMeter() {
  const before = new Map<string, { lost: number; received: number }>()
  return (reports: Iterable<Iterable<Stat>>): number => {
    let sent = 0
    let lost = 0
    let received = 0
    for (const report of reports) {
      for (const stat of report) {
        if (stat.type === 'remote-inbound-rtp') sent = Math.max(sent, stat.fractionLost ?? 0)
        if (stat.type !== 'inbound-rtp') continue
        const now = { lost: stat.packetsLost ?? 0, received: stat.packetsReceived ?? 0 }
        const last = before.get(stat.id)
        before.set(stat.id, now)
        if (!last) continue
        lost += Math.max(0, now.lost - last.lost)
        received += Math.max(0, now.received - last.received)
      }
    }
    return Math.max(sent, lost + received === 0 ? 0 : lost / (lost + received))
  }
}
