import { useId, useState } from 'react'
import { Button } from '@/components/ui/Button'
import { Modal } from '@/components/ui/Modal'
import { acceptFor } from '@/lib/fileValidation'
import { labelClass } from '@/lib/formStyles'
import type { FinancialRecord } from '../api/types'
import type { ReceiptStep } from '../hooks/receiptFlow'
import { useReceiptUpload } from '../hooks/useReceiptUpload'
import { RECEIPT_KINDS } from '../model/receipts'
import { ErrorNote } from './parts'

const stepWords: Record<ReceiptStep, string> = {
  sending: 'Sending the file…',
  checking: 'Checking the file. This can take a minute.',
}

interface Props {
  record: FinancialRecord
  onClose: () => void
  onAttached: () => void
}

export function ReceiptAttachControl({ record, onClose, onAttached }: Readonly<Props>) {
  const inputId = useId()
  const [file, setFile] = useState<File | null>(null)
  const { attach, step, busy, error, modal } = useReceiptUpload(record, onAttached)
  const isReplacing = record.receipt_document_id !== null
  return (
    <>
      <Modal
        open
        onClose={onClose}
        title={isReplacing ? 'Replace the receipt?' : 'Attach a receipt'}
        size="sm"
        footer={
          <>
            <Button onClick={onClose}>{busy ? 'Stop' : 'Close'}</Button>
            <Button variant="primary" disabled={!file || busy} onClick={() => file && void attach(file)}>
              {busy ? 'Working…' : 'Attach'}
            </Button>
          </>
        }
      >
        <div className="space-y-3">
          <p className="text-sm text-ink">
            {isReplacing
              ? `The new file takes the place of the one on “${record.description}”.`
              : `For “${record.description}”. One receipt belongs to one record, and once attached it can be replaced but not taken away.`}
          </p>
          <div className="space-y-1.5">
            <label htmlFor={inputId} className={labelClass}>
              PDF or picture, up to 20 MB
            </label>
            <input
              id={inputId}
              type="file"
              accept={acceptFor(RECEIPT_KINDS)}
              disabled={busy}
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
              className="block w-full text-sm text-ink file:mr-3 file:rounded-lg file:border file:border-line file:bg-surface file:px-3 file:py-1.5 file:text-sm file:text-ink"
            />
          </div>
          {step && (
            <p role="status" className="text-sm text-ink-soft">
              {stepWords[step]}
            </p>
          )}
          <ErrorNote message={busy ? null : error} />
        </div>
      </Modal>
      {modal}
    </>
  )
}
