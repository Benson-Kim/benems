/**
 * How far behind the newest frame another may still arrive. One count runs over everything a person sends, so this
 * covers sound that waits for a late picture.
 */
const REACH = 4096

/** Remembers which frames were taken, so none is taken a second time. */
export class ReplayWindow {
  #newest = -1n
  readonly #taken = new Set<bigint>()

  isNew(ctr: bigint): boolean {
    return ctr > this.#newest - BigInt(REACH) && !this.#taken.has(ctr)
  }

  /** False when the frame was taken before. Ask only after its tag was checked, or anyone could move the window. */
  take(ctr: bigint): boolean {
    if (!this.isNew(ctr)) return false
    this.#taken.add(ctr)
    if (ctr > this.#newest) this.#newest = ctr
    if (this.#taken.size > 2 * REACH) {
      for (const one of this.#taken) if (one <= this.#newest - BigInt(REACH)) this.#taken.delete(one)
    }
    return true
  }
}
