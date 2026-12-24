export interface KeyPress {
  key: string
  shiftKey: boolean
  /** the key is being held down */
  repeat: boolean
  /** A control inside the dialog, such as an open list, already used the key. */
  defaultPrevented: boolean
}

export interface FocusPlace {
  /** how many elements in the dialog can take focus */
  items: number
  /** which of them has it, or -1 */
  at: number
  /** whether something within the dialog has it, listed or not */
  inside: boolean
}

export type DialogKeyAction = 'close' | 'first' | 'last' | 'dialog'

/** What a key does to the dialog on top: close it, or move focus round so that it never leaves. Null leaves the key alone. */
export function dialogKeyAction({ key, shiftKey, repeat, defaultPrevented }: KeyPress, { items, at, inside }: FocusPlace): DialogKeyAction | null {
  if (defaultPrevented) return null
  // Holding Escape must not go on to close the form under a confirmation.
  if (key === 'Escape') return repeat ? null : 'close'
  if (key !== 'Tab') return null
  if (items === 0) return 'dialog'
  if (shiftKey) return !inside || at === 0 ? 'last' : null
  return !inside || at === items - 1 ? 'first' : null
}
