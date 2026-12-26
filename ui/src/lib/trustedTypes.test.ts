import { afterEach, describe, expect, it, vi } from 'vitest'

const load = async (trustedTypes?: unknown) => {
  vi.resetModules()
  vi.stubGlobal('window', { location: { href: 'https://benems.test/graduates', origin: 'https://benems.test' }, trustedTypes })
  return import('./trustedTypes')
}

afterEach(() => vi.unstubAllGlobals())

describe('the Trusted Types policy', () => {
  it('is registered once, under the name the server allows, with a rule for script addresses only', async () => {
    const createPolicy = vi.fn((_name: string, rules: object) => rules)
    const { trustedScriptUrl } = await load({ createPolicy })
    expect(createPolicy).toHaveBeenCalledTimes(1)
    const [name, rules] = createPolicy.mock.calls[0]
    expect(name).toBe('benems-ui')
    expect(Object.keys(rules)).toEqual(['createScriptURL'])
    expect(trustedScriptUrl('/assets/worker.js')).toBe('https://benems.test/assets/worker.js')
  })

  it.each([
    ['in a browser with Trusted Types', { createPolicy: (_name: string, rules: object) => rules }],
    ['in a browser without them', undefined],
  ])('refuses a script from anywhere else %s', async (_case, trustedTypes) => {
    const { trustedScriptUrl } = await load(trustedTypes)
    for (const url of ['https://elsewhere.test/a.js', '//elsewhere.test/a.js', 'data:text/javascript,1', 'blob:https://benems.test/1', 'javascript:alert(1)']) {
      expect(() => trustedScriptUrl(url)).toThrow(/only from this site/)
    }
    expect(trustedScriptUrl(new URL('https://benems.test/a.js'))).toBe('https://benems.test/a.js')
  })
})
