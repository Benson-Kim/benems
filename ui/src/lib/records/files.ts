import { UserFacingError } from '@/lib/errors'

export type StoredFileStatus = 'awaiting_upload' | 'uploading' | 'queued' | 'processing' | 'available' | 'rejected' | 'failed'

/** A file the server holds. It can be used only once it is available, which is after its checks. */
export interface StoredFile {
  id: string
  file_name: string
  status: StoredFileStatus
  /** Why the check refused the file, as a code. */
  refusal: string | null
}

export const DOCUMENT_KINDS = ['pdf', 'jpeg', 'png', 'webp'] as const
export const MAX_DOCUMENT_BYTES = 20 * 1024 * 1024

const refusals: Record<string, string> = {
  unsupported_type: 'This is not a PDF, JPG, PNG or WebP file.',
  mixed_content: 'This file holds more than one kind of content. Save it again as a plain PDF or picture.',
  malware_found: 'This file was refused because it may be harmful.',
  damaged_file: 'This file is damaged. Scan or save it again.',
  too_many_pixels: 'This picture is too large. Save a smaller copy.',
  animated_image: 'This picture is animated. Save it as a still picture.',
  password_protected: 'This file is locked with a password. Save a copy without one.',
  too_complex: 'This file is too complex to check. Save a simpler copy.',
  unsafe_structure: 'This file is built in a way that cannot be checked. Save it again as a plain PDF or picture.',
  too_large_after_cleaning: 'This file is too large. Save a smaller copy.',
}

/** Why the checks refused the file, or null while it may still pass. */
export function fileProblem({ status, refusal }: Pick<StoredFile, 'status' | 'refusal'>): string | null {
  if (status === 'rejected') return refusals[refusal ?? ''] ?? 'This file did not pass the checks. Choose another one.'
  return status === 'failed' ? 'This file could not be checked. Choose it again.' : null
}

export type FileStep = 'sending' | 'checking'

export const fileStepWords: Record<FileStep, string> = {
  sending: 'Sending the file…',
  checking: 'Checking the file. This can take a minute.',
}

const PAUSE_MS = 2000
/** Two minutes of asking. The file stays on the server after that, so asking again carries on. */
const MOST_ASKS = 60

const pause = (ms: number, signal: AbortSignal) =>
  new Promise<void>((resolve, reject) => {
    const stop = () => {
      clearTimeout(timer)
      reject(signal.reason as Error)
    }
    const timer = setTimeout(() => {
      signal.removeEventListener('abort', stop)
      resolve()
    }, ms)
    signal.addEventListener('abort', stop, { once: true })
  })

interface SendCalls {
  add: () => Promise<StoredFile>
  send: (id: string, file: File, signal: AbortSignal) => Promise<unknown>
}

interface Sending {
  file: File
  signal: AbortSignal
  onStep: (step: FileStep) => void
  /** Called once the server holds the file, so a later failure never sends it twice. */
  onKept: (id: string) => void
}

export async function sendFile({ add, send }: SendCalls, { file, signal, onStep, onKept }: Sending): Promise<string> {
  onStep('sending')
  const { id, status } = await add()
  signal.throwIfAborted()
  // A retry after a lost answer finds the file already there, and the server refuses to take it twice.
  if (status === 'awaiting_upload' || status === 'uploading') await send(id, file, signal)
  onKept(id)
  return id
}

/** Waits until the server has checked the file. */
export async function checkedFile<T extends StoredFile>(get: (id: string, signal: AbortSignal) => Promise<T>, id: string, signal: AbortSignal, pauseMs = PAUSE_MS): Promise<T> {
  for (let asked = 0; asked < MOST_ASKS; asked += 1) {
    const found = await get(id, signal)
    const problem = fileProblem(found)
    if (problem) throw new UserFacingError(problem, { code: 'file_refused' })
    if (found.status === 'available') return found
    await pause(pauseMs, signal)
  }
  throw new UserFacingError('The file is still being checked. It is kept, so try again in a minute.', { code: 'file_pending' })
}
