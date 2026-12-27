import path from 'node:path'

export const PAGE_PORT = 4319
export const API_PORT = 8319
export const SOCKET_PORT = 8320
/** By name and not by number, because a passkey belongs to a name. */
export const PAGE_ORIGIN = `http://localhost:${PAGE_PORT}`
export const PEOPLE_FILE = path.resolve(import.meta.dirname, '../node_modules/.browser-tests-people.json')
