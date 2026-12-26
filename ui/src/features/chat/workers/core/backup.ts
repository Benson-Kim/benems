import { fromBase64, fromUtf8, join, sameSecret, toBase64, utf8, uuidBytes, type Bytes } from '../../model/bytes'
import type { Backup } from '../../model/workerProtocol'
import { ChatProblem } from './problem'

/** No 0, 1, I, L, O or U, which people misread when they copy a code by hand. */
const LETTERS = '23456789ABCDEFGHJKMNPQRSTVWXYZ'
const CODE_LETTERS = 32
const GROUP = 4
const PROFILE = 'recovery_code_hkdf_v1'

export function newRecoveryCode(): string {
  let code = ''
  while (code.length < CODE_LETTERS) {
    for (const byte of crypto.getRandomValues(new Uint8Array(CODE_LETTERS))) {
      // Bytes past the last whole multiple would make the first letters likelier
      if (byte < 256 - (256 % LETTERS.length) && code.length < CODE_LETTERS) code += LETTERS[byte % LETTERS.length]
    }
  }
  return (code.match(new RegExp(`.{${GROUP}}`, 'g')) ?? []).join('-')
}

export function readRecoveryCode(typed: string): string {
  const code = typed.toUpperCase().replace(/[\s-]/g, '')
  if (code.length !== CODE_LETTERS || Array.from(code).some((letter) => !LETTERS.includes(letter))) {
    throw new ChatProblem('wrong_code', 'This is not a recovery code. Check it and type it again.')
  }
  return code
}

/** Names the profile and the owner, so a server cannot offer the backup under weaker settings or to somebody else. */
const bound = (userId: string) => join(utf8('benems-chat-backup-v1'), utf8(PROFILE), uuidBytes(userId))

async function keysFrom(code: string, salt: Bytes) {
  const root = await crypto.subtle.importKey('raw', utf8(code), 'HKDF', false, ['deriveKey'])
  const from = (purpose: string) => ({ name: 'HKDF', hash: 'SHA-256', salt, info: utf8(purpose) })
  const [cipher, commit] = await Promise.all([
    crypto.subtle.deriveKey(from('benems-chat-backup-key-v1'), root, { name: 'AES-GCM', length: 256 }, false, ['encrypt', 'decrypt']),
    crypto.subtle.deriveKey(from('benems-chat-backup-commit-v1'), root, { name: 'HMAC', hash: 'SHA-256', length: 256 }, false, ['sign']),
  ])
  return { cipher, commit }
}

/** The cipher alone would open under more than one key. The tag ties the backup to the one key its code gives. */
const tagOf = async (key: CryptoKey, userId: string, nonce: Bytes, ciphertext: Bytes) =>
  new Uint8Array(await crypto.subtle.sign('HMAC', key, join(bound(userId), nonce, ciphertext)))

export async function sealBackup(code: string, userId: string, content: Bytes): Promise<Backup> {
  const salt = crypto.getRandomValues(new Uint8Array(32))
  const nonce = crypto.getRandomValues(new Uint8Array(12))
  const { cipher, commit } = await keysFrom(readRecoveryCode(code), salt)
  const ciphertext = new Uint8Array(await crypto.subtle.encrypt({ name: 'AES-GCM', iv: nonce, additionalData: bound(userId) }, cipher, content))
  return {
    kdf_profile: PROFILE,
    salt: toBase64(salt),
    nonce: toBase64(nonce),
    ciphertext: toBase64(ciphertext),
    key_commit_tag: toBase64(await tagOf(commit, userId, nonce, ciphertext)),
  }
}

export async function openBackup(code: string, userId: string, backup: Backup): Promise<string> {
  const wrong = new ChatProblem('wrong_code', 'This code does not open the backup.')
  if (backup.kdf_profile !== PROFILE) throw new ChatProblem('wrong_code', 'This backup was not made with a recovery code.')
  const { cipher, commit } = await keysFrom(readRecoveryCode(code), fromBase64(backup.salt))
  const nonce = fromBase64(backup.nonce)
  const ciphertext = fromBase64(backup.ciphertext)
  if (!sameSecret(await tagOf(commit, userId, nonce, ciphertext), fromBase64(backup.key_commit_tag))) throw wrong
  try {
    return fromUtf8(new Uint8Array(await crypto.subtle.decrypt({ name: 'AES-GCM', iv: nonce, additionalData: bound(userId) }, cipher, ciphertext)))
  } catch {
    throw wrong
  }
}
