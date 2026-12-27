export interface Clock {
  now(): number
  wait(milliseconds: number): Promise<void>
}

export const realClock: Clock = {
  now: () => performance.now(),
  wait: (milliseconds) => new Promise((resolve) => setTimeout(resolve, milliseconds)),
}

/** Lets through so many calls in any stretch of time and makes the rest wait, so a page that was taken over cannot
 * empty the store at once. */
export function paced(most: number, milliseconds: number, clock: Clock = realClock): () => Promise<void> {
  const starts: number[] = []
  let queue = Promise.resolve()
  const turn = async () => {
    const free = starts.length < most ? 0 : starts[starts.length - most] + milliseconds - clock.now()
    if (free > 0) await clock.wait(free)
    starts.push(clock.now())
    if (starts.length > most) starts.shift()
  }
  return () => (queue = queue.then(turn))
}

export const DECRYPTS = { most: 50, milliseconds: 500 } as const
