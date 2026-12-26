/**
 * The one Trusted Types policy the server's content policy allows. It has no rule for HTML or for script text, so
 * the browser refuses both everywhere; a script address passes only when it is on this origin.
 */
export const POLICY_NAME = 'benems-ui'

interface ScriptUrlPolicy {
  createScriptURL(url: string): string
}

interface PolicyFactory {
  createPolicy(name: string, rules: ScriptUrlPolicy): ScriptUrlPolicy
}

function sameOriginScript(url: string): string {
  const resolved = new URL(url, window.location.href)
  if (resolved.origin !== window.location.origin || !/^https?:$/.test(resolved.protocol)) {
    throw new TypeError('A script may be loaded only from this site.')
  }
  return resolved.href
}

const factory = typeof window === 'undefined' ? undefined : (window as { trustedTypes?: PolicyFactory }).trustedTypes
// A browser without Trusted Types gets the same check on the address, which stays a plain string there
const policy: ScriptUrlPolicy = factory?.createPolicy(POLICY_NAME, { createScriptURL: sameOriginScript }) ?? { createScriptURL: sameOriginScript }

/** The address of a worker script, in the form `new Worker()` accepts under the content policy. */
export const trustedScriptUrl = (url: string | URL): string => policy.createScriptURL(String(url))
