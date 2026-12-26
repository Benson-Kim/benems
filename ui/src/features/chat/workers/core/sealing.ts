import { copyOf, join, utf8, type Bytes } from '../../model/bytes'
import type { Shelf } from './shelf'

const IV_BYTES = 12

/** A stored item does not open: it was changed, moved to another name, or belongs to another key. */
export class BrokenSeal extends Error {
  constructor() {
    super('A stored item does not open.')
    this.name = 'BrokenSeal'
  }
}

/** One secret all others here come from. A passkey gives it again at each visit, so it is never stored with one. */
export const rootFrom = (secret: Bytes): Promise<CryptoKey> => crypto.subtle.importKey('raw', secret, 'HKDF', false, ['deriveKey'])

const from = (salt: Bytes, purpose: string) => ({ name: 'HKDF', hash: 'SHA-256', salt, info: utf8(purpose) })

export interface WorkingKeys {
  masterWrap: CryptoKey
  search: CryptoKey
}

export async function workingKeys(root: CryptoKey, salt: Bytes): Promise<WorkingKeys> {
  const [masterWrap, search] = await Promise.all([
    crypto.subtle.deriveKey(from(salt, 'benems-chat-master-wrap-v1'), root, { name: 'AES-GCM', length: 256 }, false, ['encrypt', 'decrypt']),
    crypto.subtle.deriveKey(from(salt, 'benems-chat-search-v1'), root, { name: 'HMAC', hash: 'SHA-256', length: 256 }, false, ['sign']),
  ])
  return { masterWrap, search }
}

export interface SealedShelf {
  /** Null when there is nothing. Throws BrokenSeal when there is something else than what was put there. */
  read(name: string): Promise<Bytes | null>
  write(changes: ReadonlyMap<string, Uint8Array | null>): Promise<void>
  names: Shelf['names']
}

export function sealed(shelf: Shelf, key: CryptoKey): SealedShelf {
  const under = (iv: Bytes, name: string) => ({ name: 'AES-GCM', iv, additionalData: utf8(name) })
  return {
    names: (prefix, page) => shelf.names(prefix, page),
    read: async (name) => {
      const stored = await shelf.read(name)
      if (stored === null) return null
      if (!(stored instanceof Uint8Array) || stored.length <= IV_BYTES) throw new BrokenSeal()
      const iv = copyOf(stored.subarray(0, IV_BYTES))
      try {
        return new Uint8Array(await crypto.subtle.decrypt(under(iv, name), key, copyOf(stored.subarray(IV_BYTES))))
      } catch {
        throw new BrokenSeal()
      }
    },
    write: async (changes) => {
      const entries = await Promise.all(
        Array.from(changes, async ([name, value]): Promise<[string, Bytes | null]> => {
          if (value === null) return [name, null]
          const iv = crypto.getRandomValues(new Uint8Array(IV_BYTES))
          return [name, join(iv, new Uint8Array(await crypto.subtle.encrypt(under(iv, name), key, copyOf(value))))]
        }),
      )
      await shelf.write(new Map(entries))
    },
  }
}
