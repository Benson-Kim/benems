import type { ConsentAction, ConsentAnswer } from '../api/types'

/** Goes up whenever the words below change, so an answer can be read beside what was asked. */
const POLICY = 'board-recording.2026-12'

export const CONSENT_POINTS: readonly string[] = [
  'This board meeting is not end-to-end encrypted. KenyaHELP’s call server can hear and see it.',
  'Its sound and picture are recorded once two officers of the board and everyone in the meeting have agreed.',
  'The recording is kept for 90 days, for the minutes and decisions of the board.',
  'You can take your agreement back at any time. The recording then stops for everyone, and what was recorded is deleted unless the law says it must be kept.',
]

const ANSWERS: Record<ConsentAction, string> = {
  GRANTED: 'I agree to be recorded.',
  WITHDRAWN: 'I take back my agreement to be recorded.',
}

/** The answer with a digest of the words this person was shown. */
export async function consentAnswer(action: ConsentAction): Promise<ConsentAnswer> {
  const shown = new TextEncoder().encode([POLICY, ...CONSENT_POINTS, ANSWERS[action]].join('\n'))
  const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', shown))
  return { action, policy_version_code: POLICY, client_attestation_sha256: Array.from(digest, (byte) => byte.toString(16).padStart(2, '0')).join('') }
}
