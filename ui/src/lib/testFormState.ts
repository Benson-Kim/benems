/** Lets a form's saves run in a test without a page: its state is kept, and the identity check waits to be passed. */

interface FormSaves {
  save: (write: never) => void
  refuse: (message: string) => void
  error: string | null
}

let slots: unknown[] = []
let next = 0
let waiting: (() => unknown) | null = null

const slot = (first: unknown) => {
  const at = next++
  if (!(at in slots)) slots[at] = first
  return at
}

export const keepingState = (react: typeof import('react')) => ({
  ...react,
  useCallback: (work: unknown) => work,
  useRef: (value: unknown) => slots[slot({ current: value })],
  useState: (value: unknown) => {
    const at = slot(value)
    return [slots[at], (changed: unknown) => void (slots[at] = changed)]
  },
})

export const checkThatWaits = () => ({
  useStepUpGate: () => ({
    requireStepUp: (attempt: () => unknown) => void (waiting = attempt),
    prompt: null,
    failure: null,
    clearFailure: () => undefined,
  }),
})

export const passCheck = async () => void (await waiting?.())

/** Gives a function that reads the form as it stands now. */
export function openForm<T extends FormSaves>(draw: () => T): () => T {
  slots = []
  waiting = null
  return () => {
    next = 0
    return draw()
  }
}

export const aWrite = (send: (key: string) => Promise<string>) => ({
  intent: ['close'],
  send,
  settle: async () => undefined,
  onStale: () => undefined,
  fallback: 'Not saved.',
  words: { stale: 'Changed.', closed: 'Closed.' },
  stepUp: true,
})
