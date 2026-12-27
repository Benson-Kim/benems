const DATABASE = 'benems-call-starts'
const STORE = 'starts'
/** No call lasts nearly this long, and every connection gets keys of its own. */
const KEPT_MS = 30 * 86_400_000

interface Start {
  boot: number
  at: number
}

function openStore(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const opening = indexedDB.open(DATABASE, 1)
    opening.onupgradeneeded = () => opening.result.createObjectStore(STORE)
    opening.onsuccess = () => resolve(opening.result)
    opening.onerror = () => reject(opening.error ?? new Error('The browser store failed.'))
  })
}

/** Reads and writes in one transaction, so two tabs in one call never get the same number. */
export async function nextBoot(callId: string, now = Date.now()): Promise<number> {
  const database = await openStore()
  try {
    return await new Promise((resolve, reject) => {
      // The number has to be on the disk before a frame uses it, or a crash could give it out again
      const transaction = database.transaction(STORE, 'readwrite', { durability: 'strict' })
      const store = transaction.objectStore(STORE)
      let boot = 1
      const last = store.get(callId) as IDBRequest<Start | undefined>
      last.onsuccess = () => {
        boot = (last.result?.boot ?? 0) + 1
        store.put({ boot, at: now } satisfies Start, callId)
      }
      const old = store.openCursor()
      old.onsuccess = () => {
        const cursor = old.result
        if (!cursor) return
        if (cursor.key !== callId && (cursor.value as Start).at < now - KEPT_MS) cursor.delete()
        cursor.continue()
      }
      transaction.oncomplete = () => resolve(boot)
      transaction.onabort = () => reject(transaction.error ?? new Error('The browser store refused a change.'))
    })
  } finally {
    database.close()
  }
}
