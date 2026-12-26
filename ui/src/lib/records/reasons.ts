export const MIN_REASON = 3
export const MAX_REASON = 500

/** What is wrong with the reason given for a step, or null. */
export function reasonProblem(reason: string): string | null {
  const { length } = reason.trim()
  if (length < MIN_REASON) return `Give a reason of at least ${MIN_REASON} characters.`
  return length > MAX_REASON ? `Keep the reason to ${MAX_REASON} characters or fewer.` : null
}
