import { fromBase64, toBase64, toHex, type Bytes } from '../../model/bytes'
import type { SentFile } from '../../model/franking'
import { inspect, type SafeFileType } from '../../model/fileInspection'
import { ChatProblem } from './problem'

const MOST_BYTES = 16 * 1024 * 1024
const KEY_BYTES = 32
const IV_BYTES = 12

type FileKey = Omit<SentFile, 'attachment_id'>

const sha256 = async (bytes: Bytes) => toHex(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)))

/** Each file has its own key, which travels only inside the message that mentions it. */
export async function sealFile(bytes: Bytes): Promise<{ ciphertext: Bytes; key: FileKey }> {
  if (bytes.length === 0 || bytes.length > MOST_BYTES) throw new ChatProblem('unsafe_file', 'Choose a file of up to 16 MB.')
  const found = inspect(bytes)
  if (!found.safe) throw new ChatProblem('unsafe_file', found.reason)
  const raw = crypto.getRandomValues(new Uint8Array(KEY_BYTES))
  const iv = crypto.getRandomValues(new Uint8Array(IV_BYTES))
  const key = await crypto.subtle.importKey('raw', raw, 'AES-GCM', false, ['encrypt'])
  const ciphertext = new Uint8Array(await crypto.subtle.encrypt({ name: 'AES-GCM', iv }, key, bytes))
  const described = {
    plaintext_sha256: await sha256(bytes),
    ciphertext_sha256: await sha256(ciphertext),
    file_key_b64: toBase64(raw),
    file_iv_b64: toBase64(iv),
  }
  raw.fill(0)
  return { ciphertext, key: described }
}

export async function openFile(file: FileKey, ciphertext: Bytes): Promise<{ type: SafeFileType; bytes: Bytes }> {
  if ((await sha256(ciphertext)) !== file.ciphertext_sha256) throw new ChatProblem('unsafe_file', 'This is not the file that was sent.')
  let bytes: Bytes
  try {
    const key = await crypto.subtle.importKey('raw', fromBase64(file.file_key_b64), 'AES-GCM', false, ['decrypt'])
    bytes = new Uint8Array(await crypto.subtle.decrypt({ name: 'AES-GCM', iv: fromBase64(file.file_iv_b64) }, key, ciphertext))
  } catch {
    throw new ChatProblem('unsafe_file', 'This file does not open.')
  }
  if ((await sha256(bytes)) !== file.plaintext_sha256) throw new ChatProblem('unsafe_file', 'This is not the file that was sent.')
  const found = inspect(bytes)
  if (!found.safe) throw new ChatProblem('unsafe_file', found.reason)
  return { type: found.type, bytes }
}

