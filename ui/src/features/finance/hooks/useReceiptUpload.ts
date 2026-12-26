import { useEffect, useRef, useState } from 'react'
import { UserFacingError } from '@/lib/errors'
import { validateUpload } from '@/lib/fileValidation'
import { useKeyedIdempotency } from '@/lib/idempotency'
import type { FileStep } from '@/lib/records/files'
import { financeApi } from '../api/financeApi'
import type { FinancialRecord } from '../api/types'
import { MAX_RECEIPT_BYTES, RECEIPT_KINDS } from '../model/receipts'
import { sendReceipt, waitForCheck } from './receiptFlow'
import { useRecordMutations } from './useBudgetMutations'

const messageOf = (err: unknown) => (err instanceof UserFacingError ? err.message : 'The receipt could not be sent. Try again.')

const isRefused = (err: unknown) => err instanceof UserFacingError && err.code === 'file_refused'

/** Sends a receipt, waits for the server's checks, then attaches it to the record. */
export function useReceiptUpload(record: FinancialRecord, onAttached: () => void) {
  const { form, update } = useRecordMutations(record.event_id)
  const { keyFor, done } = useKeyedIdempotency()
  const [step, setStep] = useState<FileStep | null>(null)
  const [error, setError] = useState<string | null>(null)
  const kept = useRef<{ file: File; id: string } | null>(null)
  const running = useRef<AbortController | null>(null)
  useEffect(() => () => running.current?.abort(), [])

  const attach = async (chosen: File) => {
    if (running.current) return
    const control = new AbortController()
    running.current = control
    const { signal } = control
    setError(null)
    form.clear()
    try {
      if (chosen.size > MAX_RECEIPT_BYTES) throw new UserFacingError('This file is over 20 MB. Choose a smaller one.')
      const checked = await validateUpload(chosen, RECEIPT_KINDS)
      if (!checked.ok) throw new UserFacingError(checked.reason)
      const intent = JSON.stringify([record.id, chosen.name, chosen.size, chosen.lastModified])
      const id =
        kept.current?.file === chosen
          ? kept.current.id
          : await sendReceipt(financeApi, {
              eventId: record.event_id,
              file: checked.file,
              key: keyFor(intent),
              signal,
              onStep: setStep,
              onKept: (sent) => {
                kept.current = { file: chosen, id: sent }
                done(intent)
              },
            })
      setStep('checking')
      await waitForCheck(financeApi, id, signal)
      update(record, { receipt_document_id: id }, onAttached)
    } catch (err) {
      if (signal.aborted) return
      if (isRefused(err)) kept.current = null
      setError(messageOf(err))
    } finally {
      if (running.current === control) {
        running.current = null
        if (!signal.aborted) setStep(null)
      }
    }
  }

  return { attach, step, busy: step !== null || form.busy, error: error ?? form.error, modal: form.modal }
}

/** Opens a stored receipt, one at a time. */
export function useOpenReceipt() {
  const [opening, setOpening] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const open = async (id: string) => {
    if (opening) return
    setOpening(id)
    setError(null)
    try {
      await financeApi.openReceipt(id)
    } catch (err) {
      setError(err instanceof UserFacingError ? err.message : 'The receipt could not be opened. Try again.')
    } finally {
      setOpening(null)
    }
  }
  return { open, opening, error }
}
