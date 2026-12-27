/** Gives a number that was never given before for this call on this device, and has stored it by the time it answers. */
export type NextBoot = () => Promise<number>

const FRAMES_PER_BOOT = 2 ** 32
const LAST_BOOT = 2 ** 32 - 1

export interface FrameCounter {
  /** A count that no other frame has, or null while there is none to give. */
  next(): bigint | null
}

/**
 * Two frames sealed under one key and one count would give away both. A worker that starts again has forgotten its
 * count, so the upper half says which start this is and is stored before the first frame.
 */
export async function frameCounter(nextBoot: NextBoot, framesPerBoot = FRAMES_PER_BOOT): Promise<FrameCounter> {
  const start = async () => {
    const boot = await nextBoot()
    if (!Number.isSafeInteger(boot) || boot < 0 || boot > LAST_BOOT) throw new Error('This device cannot count its frames any more.')
    return BigInt(boot) << 32n
  }
  let base = await start()
  let frame = 0
  let isStarting = false

  return {
    next: () => {
      if (frame < framesPerBoot) {
        frame += 1
        return base | BigInt(frame - 1)
      }
      if (!isStarting) {
        isStarting = true
        start()
          .then((fresh) => {
            base = fresh
            frame = 0
          })
          .catch(() => undefined)
          .finally(() => {
            isStarting = false
          })
      }
      return null
    },
  }
}
