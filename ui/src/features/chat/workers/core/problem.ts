import type { ProblemCode } from '../../model/workerProtocol'

export const FORKED = 'The server showed two different lists of device keys.'

export const OTHER_LOG = 'Someone in this conversation saw another list of device keys than this browser did.'

/** Something the page has to act on or explain. Anything else that goes wrong reaches it as an unnamed failure. */
export class ChatProblem extends Error {
  readonly code: ProblemCode

  constructor(code: ProblemCode, message: string) {
    super(message)
    this.name = 'ChatProblem'
    this.code = code
  }
}
