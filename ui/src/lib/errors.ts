export class UserFacingError extends Error {
  readonly retryable: boolean

  constructor(message: string, options?: { retryable?: boolean }) {
    super(message)
    this.name = new.target.name
    this.retryable = options?.retryable ?? false
  }
}
