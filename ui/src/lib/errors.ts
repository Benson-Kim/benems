export class UserFacingError extends Error {
  readonly retryable: boolean
  /** The server's machine-readable reason, when it sent one, so callers can branch without matching text. */
  readonly code: string | null
  /** The change was sent and no answer came back, so it may have been made all the same. */
  readonly unsure: boolean

  constructor(message: string, options?: { retryable?: boolean; code?: string | null; unsure?: boolean }) {
    super(message)
    this.name = new.target.name
    this.retryable = options?.retryable ?? false
    this.code = options?.code ?? null
    this.unsure = options?.unsure ?? false
  }
}

/** What to tell the person: the error's own words when it has some for them, otherwise `fallback`. */
export const errorText = (err: unknown, fallback: string): string =>
  err instanceof UserFacingError && err.message.trim() ? err.message : fallback

/** The server asks to be left alone for a while. */
export class SlowDownError extends UserFacingError {
  /** Seconds the server asked for, or null when it did not say. */
  readonly retryAfter: number | null

  constructor(message: string, retryAfter: number | null, code: string | null) {
    super(message, { code })
    this.retryAfter = retryAfter
  }
}

/** The server refused a change because the record is no longer as the page shows it. */
export class OutdatedRecordError extends UserFacingError {}

export class StepUpRequiredError extends UserFacingError {
  constructor(message = 'Confirm it is you with your authenticator code first.') {
    super(message)
  }
}

/**
 * The server asks for the password alone, which it does only before the account has a second
 * factor. Honoured only while the account must still enrol, never for privileged actions.
 */
export class PasswordReauthRequiredError extends StepUpRequiredError {
  constructor() {
    super('Confirm your password to continue setting up sign-in.')
  }
}

export class MfaEnrollmentRequiredError extends UserFacingError {
  constructor(message = 'Set up two-step verification to continue.') {
    super(message)
  }
}

export type AccessBudgetWindow = 'hour' | 'day'

/**
 * The person opened many sensitive records in a short time. Only a second-factor check made after
 * this refusal counts, so an open step-up window does not answer it.
 */
export class AccessBudgetExceededError extends StepUpRequiredError {
  readonly window: AccessBudgetWindow | null
  readonly limit: number | null

  constructor(window: AccessBudgetWindow | null, limit: number | null) {
    const when = window === 'hour' ? 'in the last hour' : window === 'day' ? 'today' : 'recently'
    super(`You have opened a lot of sensitive records ${when}. Confirm it is you to keep going.`)
    this.window = window
    this.limit = limit
  }
}
