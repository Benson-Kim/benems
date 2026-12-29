import { OutdatedRecordError, SlowDownError, UserFacingError } from '@/lib/errors'
import { ConflictError, NotFoundError } from '@/lib/storeTypes'
import type { Answers, OwnSurvey } from '../api/types'
import { sameAnswers, typedAnswers } from '../model/answers'

/** The least time between two saves. */
export const SAVE_EVERY_MS = 30_000
/** Added at random, so that a class sharing one connection does not save in the same second. */
export const SPREAD_MS = 15_000
const LONGEST_WAIT_MS = 5 * 60_000

export type SaveState =
  | { kind: 'saved' }
  | { kind: 'unsaved' }
  | { kind: 'saving' }
  /** The answers are only on this page until the server can be reached. */
  | { kind: 'offline' }
  /** The server asked for a pause. */
  | { kind: 'waiting' }
  /** Answered somewhere else meanwhile. The person chooses which answers to keep. */
  | { kind: 'elsewhere'; theirs: OwnSurvey }
  /** The survey takes no more answers from this page. */
  | { kind: 'closed'; message: string }
  | { kind: 'refused'; message: string }

interface Calls {
  save: (answers: Answers, version: number) => Promise<OwnSurvey>
  load: () => Promise<OwnSurvey>
}

/** What a failed request means for answers that are still only on this page. */
export function stateAfter(err: unknown, fallback: string): Extract<SaveState, { message: string }> | { kind: 'offline' } | { kind: 'waiting' } | { kind: 'stale' } {
  if (err instanceof ConflictError) return { kind: 'stale' }
  if (err instanceof SlowDownError) return { kind: 'waiting' }
  if (err instanceof OutdatedRecordError) return { kind: 'closed', message: err.message }
  if (err instanceof NotFoundError) return { kind: 'closed', message: 'This survey is no longer open to you.' }
  if (err instanceof UserFacingError) return err.retryable ? { kind: 'offline' } : { kind: 'refused', message: err.message }
  return { kind: 'refused', message: fallback }
}

/**
 * Saves the answers on the page to the server from time to time. What is typed is held here, in memory, and nowhere
 * else in the browser: a shared computer keeps nothing of it once the tab is closed.
 */
export class Autosave {
  private version: number
  private latest: Answers
  private kept: Answers
  /** Every save since the last one that was answered. The server may hold one of them although nothing said so. */
  private unconfirmed: Answers[] = []
  private state: SaveState = { kind: 'saved' }
  private timer: ReturnType<typeof setTimeout> | null = null
  private running: Promise<void> | null = null
  private failures = 0
  private isLeft = false
  private sending: Promise<OwnSurvey> | null = null
  private readonly calls: Calls
  private readonly onState: (state: SaveState) => void

  constructor(survey: Pick<OwnSurvey, 'version' | 'answers'>, calls: Calls, onState: (state: SaveState) => void) {
    this.version = survey.version
    this.latest = survey.answers
    this.kept = survey.answers
    this.calls = calls
    this.onState = onState
  }

  get isDirty(): boolean {
    return !sameAnswers(this.latest, this.kept)
  }

  /** A save already planned is left where it is, so somebody who never stops typing is saved too. */
  edit(answers: Answers) {
    this.latest = answers
    if (this.state.kind === 'closed' || this.state.kind === 'elsewhere') return
    if (this.running || this.timer !== null) return
    this.show({ kind: 'unsaved' })
    this.plan(SAVE_EVERY_MS)
  }

  /** The connection is back. Everyone behind it notices at the same moment, so the save still waits a random while. */
  reconnected() {
    if (this.state.kind === 'offline' && !this.running && !this.sending) this.plan(0)
  }

  /** Saves now instead of at the planned time. What is being sent needs no save, unless sending fails. */
  async flush(): Promise<void> {
    while (this.running || this.sending) await (this.running ?? this.sending?.catch(() => undefined))
    if (!this.isDirty || this.state.kind === 'closed' || this.state.kind === 'elsewhere' || this.state.kind === 'waiting') return
    this.cancel()
    await this.run()
  }

  /** Sends the finished answers. No save can start behind them or be still on its way. */
  async submit(send: (version: number) => Promise<OwnSurvey>): Promise<OwnSurvey> {
    this.cancel()
    // Another save can have waited for the same one, and start as soon as it ends
    while (this.running) await this.running
    this.cancel()
    this.sending = this.deliver(send).finally(() => {
      this.sending = null
    })
    return this.sending
  }

  private async deliver(send: (version: number) => Promise<OwnSurvey>): Promise<OwnSurvey> {
    try {
      const sent = await send(this.version)
      this.kept = this.latest
      this.show({ kind: 'saved' })
      return sent
    } catch (err) {
      const after = stateAfter(err, '')
      if (after.kind === 'stale') await this.settleConflict()
      else {
        // The state is about saving, and answers already saved stay so when sending them fails
        if (after.kind === 'closed' || (after.kind !== 'refused' && this.isDirty)) this.show(after)
        if (after.kind !== 'closed' && this.isDirty) this.plan(this.pauseAfter(err))
      }
      throw err
    }
  }

  /** Settles answers given in two places: these stay, or the ones the server holds take their place. */
  settle(keep: 'mine' | 'theirs'): Answers {
    if (this.state.kind !== 'elsewhere') return this.latest
    const { theirs } = this.state
    this.version = theirs.version
    this.kept = theirs.answers
    if (keep === 'theirs') this.latest = theirs.answers
    this.show(this.isDirty ? { kind: 'unsaved' } : { kind: 'saved' })
    if (this.isDirty) this.plan(0)
    return this.latest
  }

  enter() {
    this.isLeft = false
  }

  /** The person moves on inside the app. What is not saved yet is sent once more, and nothing is tried after that. */
  leave() {
    void this.flush()
    this.cancel()
    this.isLeft = true
  }

  private show(state: SaveState) {
    this.state = state
    this.onState(state)
  }

  private cancel() {
    if (this.timer !== null) clearTimeout(this.timer)
    this.timer = null
  }

  private plan(after: number) {
    this.cancel()
    if (this.isLeft) return
    this.timer = setTimeout(
      () => {
        this.timer = null
        void this.run()
      },
      after + Math.random() * SPREAD_MS,
    )
  }

  private pauseAfter(err: unknown): number {
    if (err instanceof SlowDownError) return Math.max((err.retryAfter ?? 0) * 1000, SAVE_EVERY_MS)
    return Math.min(SAVE_EVERY_MS * 2 ** Math.max(this.failures - 1, 0), LONGEST_WAIT_MS)
  }

  private run(): Promise<void> {
    this.running ??= this.save().finally(() => {
      this.running = null
    })
    return this.running
  }

  private async save() {
    if (!this.isDirty) return this.show({ kind: 'saved' })
    const sending = typedAnswers(this.latest)
    if (!this.unconfirmed.some((earlier) => sameAnswers(earlier, sending))) this.unconfirmed.push(sending)
    this.show({ kind: 'saving' })
    try {
      const { version } = await this.calls.save(sending, this.version)
      this.failures = 0
      this.version = version
      this.kept = sending
      this.unconfirmed = []
      this.show(this.isDirty ? { kind: 'unsaved' } : { kind: 'saved' })
      if (this.isDirty) this.plan(SAVE_EVERY_MS)
    } catch (err) {
      const after = stateAfter(err, 'Your answers could not be saved. They are still on this page.')
      if (after.kind === 'stale') return this.settleConflict()
      this.show(after)
      if (after.kind === 'closed') return
      this.failures += 1
      // The same answers would be refused again, so only a later edit is worth sending.
      if (after.kind !== 'refused' || !sameAnswers(sending, this.latest)) this.plan(this.pauseAfter(err))
    }
  }

  private async settleConflict() {
    try {
      const theirs = await this.calls.load()
      if (theirs.status !== 'assigned') return this.show({ kind: 'closed', message: 'This survey has already been sent.' })
      // The answer to an earlier save can be lost on the way. The server then holds these very answers.
      if ([this.latest, ...this.unconfirmed].some((mine) => sameAnswers(theirs.answers, mine))) {
        this.version = theirs.version
        this.kept = theirs.answers
        this.unconfirmed = []
        this.show(this.isDirty ? { kind: 'unsaved' } : { kind: 'saved' })
        if (this.isDirty) this.plan(SAVE_EVERY_MS)
        return
      }
      this.show({ kind: 'elsewhere', theirs })
    } catch (err) {
      this.failures += 1
      this.show({ kind: 'offline' })
      this.plan(this.pauseAfter(err))
    }
  }
}
