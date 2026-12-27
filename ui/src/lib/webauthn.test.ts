import { afterEach, describe, expect, it, vi } from 'vitest'
import { askPasskey, createPasskey, credentialToJson, fromBase64Url, getPasskey, passkeyErrorMessage, toBase64Url, unwrapPublicKey } from './webauthn'
import { UserFacingError } from './errors'

const bytes = (...values: number[]) => Uint8Array.from(values).buffer
const OPTIONS = { request_options: { publicKey: { challenge: 'AQID', rpId: 'app.test', allowCredentials: [{ type: 'public-key', id: '-_8' }] } } }

function fakeCredential(over: Record<string, unknown> = {}, response: Record<string, unknown> = {}) {
  const rawId = bytes(1, 2, 3)
  return {
    id: toBase64Url(rawId),
    rawId,
    type: 'public-key',
    authenticatorAttachment: 'platform',
    getClientExtensionResults: () => ({ credProps: { rk: true } }),
    response: { clientDataJSON: bytes(9), authenticatorData: bytes(8), signature: bytes(7), userHandle: bytes(), ...response },
    ...over,
  } as unknown as Credential
}

function stubPlatform(credentials: Partial<CredentialsContainer>, statics: Record<string, unknown> = {}) {
  vi.stubGlobal('window', { isSecureContext: true })
  vi.stubGlobal('navigator', { credentials })
  vi.stubGlobal('PublicKeyCredential', statics)
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('Base64URL', () => {
  it('encodes without padding using the URL alphabet, and round-trips', () => {
    const data = bytes(0xfb, 0xff, 0xbf)
    expect(toBase64Url(data)).toBe('-_-_')
    expect(toBase64Url(bytes(1))).toBe('AQ')
    expect(new Uint8Array(fromBase64Url('-_-_'))).toEqual(new Uint8Array(data))
    expect(new Uint8Array(fromBase64Url('AQ'))).toEqual(Uint8Array.of(1))
  })

  it('encodes a view over part of a buffer', () => {
    expect(toBase64Url(new Uint8Array([0, 1, 2, 3]).subarray(1, 2))).toBe('AQ')
  })
})

describe('unwrapPublicKey', () => {
  it('reads options at the top level or under data', () => {
    expect(unwrapPublicKey(OPTIONS, 'request_options')).toMatchObject({ challenge: 'AQID' })
    expect(unwrapPublicKey({ data: OPTIONS }, 'request_options')).toMatchObject({ rpId: 'app.test' })
  })

  it('refuses a body without options', () => {
    expect(() => unwrapPublicKey({ request_options: {} }, 'request_options')).toThrow(UserFacingError)
    expect(() => unwrapPublicKey(OPTIONS, 'creation_options')).toThrow(UserFacingError)
  })
})

describe('credentialToJson', () => {
  it('builds the JSON form by hand, keeping extension results and a null empty user handle', () => {
    expect(credentialToJson(fakeCredential())).toEqual({
      id: 'AQID',
      rawId: 'AQID',
      type: 'public-key',
      authenticatorAttachment: 'platform',
      response: { clientDataJSON: 'CQ', authenticatorData: 'CA', signature: 'Bw', userHandle: null },
      clientExtensionResults: { credProps: { rk: true } },
    })
  })

  it('keeps a non-empty user handle', () => {
    expect(credentialToJson(fakeCredential({}, { userHandle: bytes(5) })).response).toMatchObject({ userHandle: 'BQ' })
  })

  it('refuses a credential whose id does not match its raw id', () => {
    expect(() => credentialToJson(fakeCredential({ id: 'other' }))).toThrow(/inconsistent/)
  })

  it('uses the browser toJSON when present, adding extension results it leaves out', () => {
    const json = credentialToJson(fakeCredential({ toJSON: () => ({ id: 'AQID', response: {} }) }))
    expect(json).toMatchObject({ id: 'AQID', clientExtensionResults: { credProps: { rk: true } } })
  })

  it('treats a missing credential as cancelled', () => {
    expect(() => credentialToJson(null)).toThrow(/cancelled/)
  })
})

describe('passkeyErrorMessage', () => {
  it.each([
    ['NotAllowedError', /cancelled or timed out/],
    ['InvalidStateError', /already registered/],
    ['AbortError', /stopped/],
    ['SecurityError', /cannot be used on this address/],
    ['UnknownError', /could not be used/],
  ])('%s', (name, message) => {
    expect(passkeyErrorMessage(new DOMException('x', name))).toMatch(message)
  })
})

describe('passkey ceremonies', () => {
  it('refuses outside a secure context', async () => {
    vi.stubGlobal('window', { isSecureContext: false })
    vi.stubGlobal('navigator', { credentials: { get: vi.fn() } })
    vi.stubGlobal('PublicKeyCredential', {})
    await expect(getPasskey(OPTIONS)).rejects.toThrow(/secure connection/)
  })

  it('decodes the challenge and allowed ids, passes the abort signal, and returns the JSON credential', async () => {
    const get = vi.fn().mockResolvedValue(fakeCredential())
    stubPlatform({ get })
    const signal = new AbortController().signal
    const json = await getPasskey(OPTIONS, signal)
    const { publicKey, signal: passed } = get.mock.calls[0][0] as { publicKey: PublicKeyCredentialRequestOptions; signal: AbortSignal }
    expect(passed).toBe(signal)
    expect(new Uint8Array(publicKey.challenge as ArrayBuffer)).toEqual(Uint8Array.of(1, 2, 3))
    expect(new Uint8Array(publicKey.allowCredentials?.[0].id as ArrayBuffer)).toEqual(Uint8Array.of(0xfb, 0xff))
    expect(json.id).toBe('AQID')
  })

  it('prefers the browser JSON parser when it has one', async () => {
    const parsed = { challenge: bytes(1) }
    const parseRequestOptionsFromJSON = vi.fn().mockReturnValue(parsed)
    const get = vi.fn().mockResolvedValue(fakeCredential())
    stubPlatform({ get }, { parseRequestOptionsFromJSON })
    await getPasskey(OPTIONS)
    expect(parseRequestOptionsFromJSON).toHaveBeenCalledWith(OPTIONS.request_options.publicKey)
    expect(get.mock.calls[0][0].publicKey).toBe(parsed)
  })

  it('explains a duplicate registration, and lets an abort through unchanged', async () => {
    const body = { creation_options: { publicKey: { challenge: 'AQ', user: { id: 'Ag', name: 'a' }, rp: { name: 'x' }, pubKeyCredParams: [] } } }
    stubPlatform({ create: vi.fn().mockRejectedValue(new DOMException('dup', 'InvalidStateError')) })
    await expect(createPasskey(body)).rejects.toThrow(/already registered/)
    stubPlatform({ create: vi.fn().mockRejectedValue(new DOMException('stop', 'AbortError')) })
    await expect(createPasskey(body)).rejects.toMatchObject({ name: 'AbortError' })
  })
})

describe('a new passkey', () => {
  it('is made able to keep a secret, on top of what the server asked for', async () => {
    const create = vi.fn<(asked: CredentialCreationOptions) => Promise<Credential>>(async () => fakeCredential())
    stubPlatform({ create } as unknown as CredentialsContainer)
    await createPasskey({ creation_options: { publicKey: { challenge: 'AQ', user: { id: 'Ag' }, extensions: { credProps: true } } } })
    expect(create.mock.calls[0][0].publicKey?.extensions).toEqual({ credProps: true, prf: {} })
  })
})

describe('askPasskey', () => {
  const question = { challenge: Uint8Array.of(1), salt: Uint8Array.of(2), credentialId: Uint8Array.of(3) }
  const answering = (prf: unknown) => vi.fn<(asked: CredentialRequestOptions) => Promise<Credential>>(async () => fakeCredential({ getClientExtensionResults: () => ({ prf }) }))

  it('asks the one passkey for the secret under the salt, and always checks who it is', async () => {
    const get = answering({ results: { first: bytes(4, 5) } })
    stubPlatform({ get } as unknown as CredentialsContainer)
    const answer = await askPasskey(question)
    expect(answer.secret).toEqual(Uint8Array.of(4, 5))
    expect(answer.credentialId).toEqual(Uint8Array.of(1, 2, 3))
    const asked = get.mock.calls[0][0].publicKey
    expect(asked).toMatchObject({ userVerification: 'required', extensions: { prf: { eval: { first: question.salt } } } })
    expect(asked?.allowCredentials).toEqual([{ type: 'public-key', id: question.credentialId }])
  })

  it('says so when the passkey keeps no secret', async () => {
    stubPlatform({ get: answering(undefined) } as unknown as CredentialsContainer)
    expect((await askPasskey(question)).secret).toBeNull()
  })
})
