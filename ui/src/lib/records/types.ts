/** One page of a list, and where the next one starts. */
export interface CursorPage<T> {
  items: T[]
  next_cursor: string | null
}

export interface WriteOptions {
  /** Sent again unchanged when the same change is retried, so it is applied once. */
  key: string
}

export interface ChangeOptions extends WriteOptions {
  /** The version the person was looking at. */
  version: number
}

/** What a person is told before something happens. */
export interface Confirmation {
  readonly title: string
  readonly consequence: string
  readonly confirm: string
  /** It cannot be undone from here. */
  readonly permanent?: boolean
  readonly needsReason?: boolean
}
