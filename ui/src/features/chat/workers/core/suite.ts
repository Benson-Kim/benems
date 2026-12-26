import { ciphersuites, getCiphersuiteImpl, type CiphersuiteImpl, type Signature } from 'ts-mls'
import { p256 } from '@noble/curves/nist.js'
import { copyOf, type Bytes } from '../../model/bytes'

export interface Identity {
  privateKey: CryptoKey
  publicKey: Bytes
}

const CURVE = { name: 'ECDSA', namedCurve: 'P-256' } as const
const SIGNING = { name: 'ECDSA', hash: 'SHA-256' } as const

/** Stands where the protocol library keeps a signing key. The real one stays inside the browser and has no bytes to give. */
export const KEY_STAYS_IN_THE_BROWSER: Bytes = Uint8Array.of(0)

export async function newIdentity(): Promise<Identity> {
  const pair = await crypto.subtle.generateKey(CURVE, false, ['sign', 'verify'])
  return { privateKey: pair.privateKey, publicKey: new Uint8Array(await crypto.subtle.exportKey('raw', pair.publicKey)) }
}

/** The browser writes a signature as two plain numbers. The protocol and the server read the DER form. */
export async function signWith(identity: Identity, message: Uint8Array): Promise<Bytes> {
  const plain = new Uint8Array(await crypto.subtle.sign(SIGNING, identity.privateKey, copyOf(message)))
  return copyOf(p256.Signature.fromBytes(plain, 'compact').toBytes('der'))
}

export async function isSignedBy(publicKey: Uint8Array, message: Uint8Array, signature: Uint8Array): Promise<boolean> {
  let plain: Bytes
  let key: CryptoKey
  try {
    plain = copyOf(p256.Signature.fromBytes(signature, 'der').toBytes('compact'))
    key = await crypto.subtle.importKey('raw', copyOf(publicKey), CURVE, false, ['verify'])
  } catch {
    return false
  }
  return crypto.subtle.verify(SIGNING, key, plain, copyOf(message))
}

function signatureOf(identity: Identity): Signature {
  return {
    sign: (_, message) => signWith(identity, message),
    verify: isSignedBy,
    keygen: () => Promise.reject(new Error('A device has one identity key, made when it is added.')),
  }
}

export async function suiteFor(identity: Identity): Promise<CiphersuiteImpl> {
  const suite = await getCiphersuiteImpl('MLS_128_DHKEMP256_AES128GCM_SHA256_P256')
  return { ...suite, signature: signatureOf(identity) }
}

export const SUITE_ID = ciphersuites.MLS_128_DHKEMP256_AES128GCM_SHA256_P256
