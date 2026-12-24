export class UserFacingError extends Error {
  readonly retryable: boolean
  /** The server's machine-readable reason, when it sent one, so callers can branch without matching text. */
  readonly code: string | null

  constructor(message: string, options?: { retryable?: boolean; code?: string | null }) {
    super(message)
    this.name = new.target.name
    this.retryable = options?.retryable ?? false
    this.code = options?.code ?? null
  }
}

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
