import type { ReceiptFile } from '../api/types'

export const RECEIPT_KINDS = ['pdf', 'jpeg', 'png', 'webp'] as const
export const MAX_RECEIPT_BYTES = 20 * 1024 * 1024

const refusals: Record<string, string> = {
  unsupported_type: 'This is not a PDF, JPG, PNG or WebP file.',
  mixed_content: 'This file holds more than one kind of content. Save it again as a plain PDF or picture.',
  malware_found: 'This file was refused because it may be harmful.',
  damaged_file: 'This file is damaged. Scan or save the receipt again.',
  too_many_pixels: 'This picture is too large. Save a smaller copy.',
  animated_image: 'This picture is animated. Save it as a still picture.',
  password_protected: 'This file is locked with a password. Save a copy without one.',
  too_complex: 'This file is too complex to check. Save a simpler copy.',
  unsafe_structure: 'This file is built in a way that cannot be checked. Save it again as a plain PDF or picture.',
  too_large_after_cleaning: 'This file is too large. Save a smaller copy.',
}

/** Why the checks refused the file, or null while it may still pass. */
export function receiptProblem({ status, refusal }: ReceiptFile): string | null {
  if (status === 'rejected') return refusals[refusal ?? ''] ?? 'This file did not pass the checks. Choose another one.'
  return status === 'failed' ? 'This file could not be checked. Choose it again.' : null
}
