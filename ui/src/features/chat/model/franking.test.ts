// @vitest-environment node
import { expect, it } from 'vitest'
import cases from '../../../../../api/tests/chat/reportable_messages.json'
import { canonicalPayload, packMessage, unpackMessage } from './franking'

/** The server's tests read the same cases against its report form: what a browser shows must be possible to report. */
it.each(cases.cases)('shows $name only when it can be reported', ({ files, file, characters, character = 'a', fits }) => {
  const payload = {
    ...cases.message,
    text: characters === undefined ? cases.message.text : character.repeat(characters),
    attachments: Array.from({ length: files }, () => ({ ...cases.file, ...file })),
  }
  const packed = packMessage(new Uint8Array(32), canonicalPayload(payload))
  expect(unpackMessage(packed) !== null).toBe(fits)
})
