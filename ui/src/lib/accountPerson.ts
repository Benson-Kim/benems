import { asRecord, text } from './authHttp'

/** The holder of an account, as the access pages show them. */
export interface Person {
  id: string
  name: string
  email: string
}

export const nameOf = (person: Omit<Person, 'id'>) => person.name || person.email || 'This person'

/** Sent along with a visit to another page: in the address, a name would stay in the browser history. */
export type PersonDetails = Omit<Person, 'id'>

export const personFrom = (id: string, visit: unknown): Person => {
  const { name, email } = asRecord(visit)
  return { id, name: text(name), email: text(email) }
}
