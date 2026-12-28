import type { CallKeyMessage } from '@/features/chat'
import { identityOf } from '../../model/mediaProtocol'
import { ReplayWindow } from './replayWindow'
import { frameKey, type FrameKey } from './sframe'

/** Frames sealed just before the keys changed are still on their way for a moment. */
const OLD_KEYS_LAST_MS = 5000
const LARGEST_LEAF = 0xffff
const LARGEST_REJOIN = 2 ** 40 - 1

interface KidParts {
  rejoin_seq: number
  leaf_index: number
  /** The last eight bits. The keys at hand tell which epoch is meant. */
  epoch: number
}

export function kidOf({ rejoin_seq, leaf_index, epoch }: KidParts): bigint {
  if (leaf_index < 0 || leaf_index > LARGEST_LEAF || rejoin_seq < 0 || rejoin_seq > LARGEST_REJOIN) throw new RangeError('A frame cannot name this place.')
  return (BigInt(rejoin_seq) << 24n) | (BigInt(leaf_index) << 8n) | (BigInt(epoch) & 0xffn)
}

export const partsOf = (kid: bigint): KidParts => ({
  rejoin_seq: Number(kid >> 24n),
  leaf_index: Number((kid >> 8n) & 0xffffn),
  epoch: Number(kid & 0xffn),
})

interface EpochKeys {
  epoch: number
  ownLeaf: number
  /** Whose device holds each place in the encryption, as this device's own copy says and not as the server does. */
  members: Map<number, string>
  /** What each connection's keys are made from. */
  bases: Map<number, CryptoKey>
  derived: Map<bigint, Promise<FrameKey>>
  windows: Map<bigint, ReplayWindow>
  sas: Uint8Array | null
  /** When its frames are no longer taken. Null for the newest. */
  until: number | null
}

export interface SenderKey {
  identity: string
  rejoinSeq: number
  key: Promise<FrameKey>
  window: ReplayWindow
}

export type KeyRing = ReturnType<typeof keyRing>

/** The keys of a call, by the epoch they belong to. */
export function keyRing(now: () => number = Date.now) {
  let epochs: EpochKeys[] = []
  let required = 0

  const newest = (): EpochKeys | null => epochs[0] ?? null
  const isHeld = () => {
    const current = newest()
    return current === null || current.epoch < required
  }

  function derive(entry: EpochKeys, kid: bigint, base: CryptoKey): Promise<FrameKey> {
    const known = entry.derived.get(kid)
    if (known) return known
    const made = frameKey(base, kid)
    entry.derived.set(kid, made)
    return made
  }

  return {
    take: ({ epoch, own_leaf, members, rejoin_seq, key, sas }: CallKeyMessage) => {
      const current = newest()
      if (current && epoch < current.epoch) return
      if (!current || epoch > current.epoch) {
        if (current) current.until = now() + OLD_KEYS_LAST_MS
        const fresh: EpochKeys = {
          epoch,
          ownLeaf: own_leaf,
          members: new Map(members.map((place) => [place.leaf_index, identityOf(place)])),
          bases: new Map(),
          derived: new Map(),
          windows: new Map(),
          sas: null,
          until: null,
        }
        epochs = [fresh, ...epochs.filter((entry) => entry.until === null || entry.until > now())]
      }
      epochs[0].bases.set(rejoin_seq, key)
      if (rejoin_seq === 0) epochs[0].sas = sas
    },

    /** Someone was taken out: nothing is sent, and nothing from before is heard, until the keys have reached this epoch. */
    require: (epoch: number) => {
      required = Math.max(required, epoch)
    },

    isHeld,
    epoch: () => newest()?.epoch ?? null,
    sas: () => newest()?.sas ?? null,
    deviceCount: () => newest()?.members.size ?? 0,
    hasKeyFor: (rejoinSeq: number) => newest()?.bases.has(rejoinSeq) ?? false,

    /** The key this device seals with, or null while it must not send. */
    sendingKey: (rejoinSeq: number): Promise<FrameKey> | null => {
      const current = newest()
      const base = current?.bases.get(rejoinSeq)
      if (!current || !base || isHeld()) return null
      return derive(current, kidOf({ rejoin_seq: rejoinSeq, leaf_index: current.ownLeaf, epoch: current.epoch }), base)
    },

    /** Null for a key nobody in the group has, or one that no longer counts. */
    find: (kid: bigint): SenderKey | null => {
      const parts = partsOf(kid)
      const entry = epochs.find((one) => one.epoch % 256 === parts.epoch && one.epoch >= required && (one.until === null || one.until > now()))
      const base = entry?.bases.get(parts.rejoin_seq)
      const identity = entry?.members.get(parts.leaf_index)
      if (!entry || !base || !identity || parts.leaf_index === entry.ownLeaf) return null
      const window = entry.windows.get(kid) ?? new ReplayWindow()
      entry.windows.set(kid, window)
      return { identity, rejoinSeq: parts.rejoin_seq, key: derive(entry, kid, base), window }
    },
  }
}
