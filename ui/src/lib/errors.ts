export class UserFacingError extends Error {
  readonly retryable: boolean

  constructor(message: string, options?: { retryable?: boolean }) {
    super(message)
    this.name = new.target.name
    this.retryable = options?.retryable ?? false
  }
}

export class StepUpRequiredError extends UserFacingError {
  constructor(message = 'Confirm it is you with your authenticator code first.') {
    super(message)
  }
}

export class MfaEnrollmentRequiredError extends UserFacingError {
  constructor(message = 'Set up two-step verification to continue.') {
    super(message)
  }
}
