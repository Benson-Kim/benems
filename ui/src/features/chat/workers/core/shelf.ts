/** Where the worker keeps things between visits. */
export interface Shelf {
  read(name: string): Promise<unknown>
  /** All of them or none. Null removes. */
  write(changes: ReadonlyMap<string, unknown>): Promise<void>
  /** Names that start with the prefix, in order; with `before`, the nearest ones under that name, last first. */
  names(prefix: string, page?: { before?: string; limit: number }): Promise<string[]>
}

const STORE = 'items'

const settled = <T>(request: IDBRequest<T>) =>
  new Promise<T>((resolve, reject) => {
    request.onsuccess = () => resolve(request.result)
    request.onerror = () => reject(request.error ?? new Error('The browser store failed.'))
  })

export async function openShelf(name: string): Promise<Shelf & { close(): void }> {
  const opening = indexedDB.open(name, 1)
  opening.onupgradeneeded = () => opening.result.createObjectStore(STORE)
  const database = await settled(opening)
  // Another tab or a sign-out may delete the whole store, which waits until nobody holds it open
  database.onversionchange = () => database.close()
  const items = (mode: IDBTransactionMode) => database.transaction(STORE, mode, { durability: 'strict' }).objectStore(STORE)
  return {
    read: async (key) => (await settled(items('readonly').get(key))) ?? null,
    write: (changes) =>
      new Promise((resolve, reject) => {
        const store = items('readwrite')
        const { transaction } = store
        transaction.oncomplete = () => resolve()
        transaction.onabort = () => reject(transaction.error ?? new Error('The browser store refused a change.'))
        for (const [key, value] of changes) {
          if (value === null) store.delete(key)
          else store.put(value, key)
        }
      }),
    names: async (prefix, page) => {
      if (!page) return (await settled(items('readonly').getAllKeys(IDBKeyRange.bound(prefix, `${prefix}\uffff`)))) as string[]
      const range = IDBKeyRange.bound(prefix, page.before ?? `${prefix}\uffff`, false, true)
      const walk = items('readonly').openKeyCursor(range, 'prev')
      return new Promise((resolve, reject) => {
        const found: string[] = []
        walk.onerror = () => reject(walk.error ?? new Error('The browser store failed.'))
        walk.onsuccess = () => {
          if (!walk.result || found.length === page.limit) return resolve(found)
          found.push(String(walk.result.key))
          walk.result.continue()
        }
      })
    },
    close: () => database.close(),
  }
}

export const deleteShelf = (name: string): Promise<unknown> => settled(indexedDB.deleteDatabase(name))
