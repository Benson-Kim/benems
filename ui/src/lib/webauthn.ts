import { UserFacingError } from './errors'

type JsonObject = Record<string, unknown>

const asRecord = (value: unknown): JsonObject =>
  typeof value === 'object' && value !== null && !Array.isArray(value) ? (value as JsonObject) : {}

/** Unpadded Base64URL, the encoding the server compares byte for byte. */
export function toBase64Url(data: ArrayBuffer | ArrayBufferView): string {
  const bytes = data instanceof ArrayBuffer ? new Uint8Array(data) : new Uint8Array(data.buffer, data.byteOffset, data.byteLength)
  let binary = ''
  for (const byte of bytes) binary += String.fromCharCode(byte)
  return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
}

export function fromBase64Url(text: string): ArrayBuffer {
  const base64 = text.replace(/-/g, '+').replace(/_/g, '/')
  const binary = atob(base64 + '='.repeat((4 - (base64.length % 4)) % 4))
  const bytes = new Uint8Array(binary.length)
  for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i)
  return bytes.buffer
}

interface PublicKeyCredentialStatics {
  parseCreationOptionsFromJSON?: (options: unknown) => PublicKeyCredentialCreationOptions
  parseRequestOptionsFromJSON?: (options: unknown) => PublicKeyCredentialRequestOptions
}

function platform(): { credentials: CredentialsContainer; statics: PublicKeyCredentialStatics } {
  const statics = (globalThis as { PublicKeyCredential?: PublicKeyCredentialStatics }).PublicKeyCredential
  const secure = typeof window !== 'undefined' && window.isSecureContext === true
  const credentials = typeof navigator !== 'undefined' ? navigator.credentials : undefined
  if (!secure || !credentials || statics === undefined) {
    throw new UserFacingError('Passkeys need a secure connection and a browser that supports them. Use your authenticator app instead.')
  }
  return { credentials, statics }
}

/** The server wraps options as `{ creation_options: { publicKey } }` or `{ request_options: { publicKey } }`, sometimes under `data`. */
export function unwrapPublicKey(body: unknown, key: 'creation_options' | 'request_options'): JsonObject {
  const root = asRecord(body)
  const wrapper = asRecord(asRecord(root.data)[key] ?? root[key])
  const publicKey = asRecord(wrapper.publicKey)
  if (Object.keys(publicKey).length === 0) throw new UserFacingError('The server did not send passkey options. Try again.')
  return publicKey
}

const decodeDescriptors = (list: unknown) =>
  Array.isArray(list)
    ? list.map((d) => {
        const item = asRecord(d)
        return { ...item, id: fromBase64Url(String(item.id ?? '')) } as PublicKeyCredentialDescriptor
      })
    : undefined

function creationOptions(json: JsonObject, statics: PublicKeyCredentialStatics): PublicKeyCredentialCreationOptions {
  if (statics.parseCreationOptionsFromJSON) return statics.parseCreationOptionsFromJSON(json)
  const user = asRecord(json.user)
  return {
    ...(json as unknown as PublicKeyCredentialCreationOptions),
    challenge: fromBase64Url(String(json.challenge ?? '')),
    user: { ...(user as unknown as PublicKeyCredentialUserEntity), id: fromBase64Url(String(user.id ?? '')) },
    excludeCredentials: decodeDescriptors(json.excludeCredentials),
  }
}

function requestOptions(json: JsonObject, statics: PublicKeyCredentialStatics): PublicKeyCredentialRequestOptions {
  if (statics.parseRequestOptionsFromJSON) return statics.parseRequestOptionsFromJSON(json)
  return {
    ...(json as unknown as PublicKeyCredentialRequestOptions),
    challenge: fromBase64Url(String(json.challenge ?? '')),
    allowCredentials: decodeDescriptors(json.allowCredentials),
  }
}

/** JSON form of a credential; built by hand where the browser has no `toJSON()`. */
export function credentialToJson(credential: Credential | null): JsonObject {
  if (!credential) throw new UserFacingError('The passkey request was cancelled.')
  const pkc = credential as PublicKeyCredential & { toJSON?: () => unknown }
  const extensions = typeof pkc.getClientExtensionResults === 'function' ? pkc.getClientExtensionResults() : {}
  const rawId = toBase64Url(pkc.rawId)
  if (pkc.id !== rawId) throw new UserFacingError('The passkey returned an inconsistent identifier. Try again.')
  if (typeof pkc.toJSON === 'function') {
    const json = asRecord(pkc.toJSON())
    return { ...json, clientExtensionResults: json.clientExtensionResults ?? extensions }
  }
  const response = pkc.response as AuthenticatorResponse & {
    attestationObject?: ArrayBuffer
    authenticatorData?: ArrayBuffer
    signature?: ArrayBuffer
    userHandle?: ArrayBuffer | null
    getTransports?: () => string[]
  }
  const encoded: JsonObject = { clientDataJSON: toBase64Url(response.clientDataJSON) }
  if (response.attestationObject) {
    encoded.attestationObject = toBase64Url(response.attestationObject)
    if (typeof response.getTransports === 'function') encoded.transports = response.getTransports()
  }
  if (response.authenticatorData) encoded.authenticatorData = toBase64Url(response.authenticatorData)
  if (response.signature) encoded.signature = toBase64Url(response.signature)
  if ('userHandle' in response) {
    encoded.userHandle = response.userHandle && response.userHandle.byteLength > 0 ? toBase64Url(response.userHandle) : null
  }
  return {
    id: rawId,
    rawId,
    type: pkc.type,
    authenticatorAttachment: pkc.authenticatorAttachment ?? null,
    response: encoded,
    clientExtensionResults: extensions,
  }
}

/** Plain-language reasons for the ways a ceremony ends without a credential. */
export function passkeyErrorMessage(err: unknown): string {
  const name = err instanceof DOMException || (err instanceof Error && err.name) ? (err as Error).name : ''
  switch (name) {
    case 'NotAllowedError':
      return 'The passkey request was cancelled or timed out.'
    case 'InvalidStateError':
      return 'This passkey is already registered on this device.'
    case 'AbortError':
      return 'The passkey request was stopped.'
    case 'SecurityError':
      return 'Passkeys cannot be used on this address.'
    default:
      return err instanceof UserFacingError ? err.message : 'The passkey could not be used. Try again or use your authenticator app.'
  }
}

async function ceremony<T>(run: () => Promise<T>): Promise<T> {
  try {
    return await run()
  } catch (err) {
    // An abort is the caller's own doing (page closed, dialog cancelled): let it see the abort, not an error message
    if (err instanceof UserFacingError || (err instanceof DOMException && err.name === 'AbortError')) throw err
    throw new UserFacingError(passkeyErrorMessage(err))
  }
}

export async function createPasskey(optionsBody: unknown, signal?: AbortSignal): Promise<JsonObject> {
  const { credentials, statics } = platform()
  const asked = creationOptions(unwrapPublicKey(optionsBody, 'creation_options'), statics)
  // Many passkeys can keep a secret for encrypted conversations only when that was asked for as they were made
  const publicKey = { ...asked, extensions: { ...asked.extensions, prf: {} } }
  return ceremony(async () => credentialToJson(await credentials.create({ publicKey, signal })))
}

export async function getPasskey(optionsBody: unknown, signal?: AbortSignal): Promise<JsonObject> {
  const { credentials, statics } = platform()
  const publicKey = requestOptions(unwrapPublicKey(optionsBody, 'request_options'), statics)
  return ceremony(async () => credentialToJson(await credentials.get({ publicKey, signal })))
}

export interface PasskeyAnswer {
  credentialId: Uint8Array<ArrayBuffer>
  signature: Uint8Array<ArrayBuffer>
  authenticatorData: Uint8Array<ArrayBuffer>
  clientData: Uint8Array<ArrayBuffer>
  /** The same 32 bytes each time this passkey is asked with the same salt; null when the passkey cannot give any. */
  secret: Uint8Array<ArrayBuffer> | null
}

interface PasskeyQuestion {
  challenge: Uint8Array<ArrayBuffer>
  salt: Uint8Array<ArrayBuffer>
  /** Asks for this passkey only. Without it the person chooses one. */
  credentialId?: Uint8Array<ArrayBuffer>
}

/** Has a passkey sign a challenge made on this device, and give the secret it keeps for `salt`. */
export async function askPasskey({ challenge, salt, credentialId }: PasskeyQuestion, signal?: AbortSignal): Promise<PasskeyAnswer> {
  const { credentials } = platform()
  const publicKey: PublicKeyCredentialRequestOptions = {
    challenge,
    userVerification: 'required',
    extensions: { prf: { eval: { first: salt } } },
    ...(credentialId ? { allowCredentials: [{ type: 'public-key', id: credentialId }] } : {}),
  }
  return ceremony(async () => {
    const credential = (await credentials.get({ publicKey, signal })) as PublicKeyCredential | null
    if (!credential) throw new UserFacingError('The passkey request was cancelled.')
    const response = credential.response as AuthenticatorAssertionResponse
    const secret = credential.getClientExtensionResults().prf?.results?.first
    return {
      credentialId: new Uint8Array(credential.rawId),
      signature: new Uint8Array(response.signature),
      authenticatorData: new Uint8Array(response.authenticatorData),
      clientData: new Uint8Array(response.clientDataJSON),
      secret: secret instanceof ArrayBuffer ? new Uint8Array(secret) : null,
    }
  })
}
