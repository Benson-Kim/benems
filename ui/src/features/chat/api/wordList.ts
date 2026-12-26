import { getSignedInUserSnapshot, subscribeSession } from '@/lib/session'
import { isWordShelf, searchShelfName } from '../model/shelfNames'

/** Whoever uses this browser next must not learn even which words were written. */
export async function dropWordListsOfOthers(): Promise<void> {
  const { authStatus, accountId } = getSignedInUserSnapshot()
  if (authStatus === 'loading' || typeof indexedDB === 'undefined') return
  const own = authStatus === 'authenticated' ? searchShelfName(accountId) : null
  for (const { name } of await indexedDB.databases()) {
    if (name && isWordShelf(name) && name !== own) indexedDB.deleteDatabase(name)
  }
}

/** Runs with the app and not with the conversations, which may never have been opened in this tab. */
export const watchWordLists = () => subscribeSession(() => void dropWordListsOfOthers().catch(() => undefined))
