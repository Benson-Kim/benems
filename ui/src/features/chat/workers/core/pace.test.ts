import { expect, it } from 'vitest'
import { DECRYPTS, paced } from './pace'

it('never lets more than fifty through in any half second', async () => {
  let time = 0
  const starts: number[] = []
  const turn = paced(DECRYPTS.most, DECRYPTS.milliseconds, {
    now: () => time,
    wait: (milliseconds) => {
      time += milliseconds
      return Promise.resolve()
    },
  })
  for (let call = 0; call < 180; call += 1) {
    await turn()
    starts.push(time)
    time += 1
  }
  for (const [at, start] of starts.entries()) {
    const within = starts.slice(at).filter((other) => other < start + DECRYPTS.milliseconds)
    expect(within.length).toBeLessThanOrEqual(DECRYPTS.most)
  }
})
