import type { ProblemCode } from '../../model/workerProtocol'

/** Something the page has to act on or explain. Anything else that goes wrong reaches it as an unnamed failure. */
export class ChatProblem extends Error {
  readonly code: ProblemCode

  constructor(code: ProblemCode, message: string) {
    super(message)
    this.name = 'ChatProblem'
    this.code = code
  }
}
