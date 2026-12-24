import { useRef, useState } from 'react'
import { UploadCloud, X } from 'lucide-react'
import { Button } from '@/components/ui/Button'
import { acceptFor, validateUpload, type UploadKind } from '@/lib/fileValidation'

const DEFAULT_KINDS: readonly UploadKind[] = ['pdf', 'jpeg', 'png']
const DEFAULT_MAX_BYTES = 10 * 1024 * 1024

interface Props {
  file?: File | null
  onFileSelect?: (file: File | null) => void
  kinds?: readonly UploadKind[]
  maxBytes?: number
  hint?: string
}

export function AttachmentsDropzone({
  file: controlledFile,
  onFileSelect,
  kinds = DEFAULT_KINDS,
  maxBytes = DEFAULT_MAX_BYTES,
  hint = 'Accepted formats: PDF, JPG, PNG  |  Maximum file size: 10MB',
}: Readonly<Props>) {
  const [ownFile, setOwnFile] = useState<File | null>(controlledFile ?? null)
  const file = controlledFile !== undefined ? controlledFile : ownFile
  const [error, setError] = useState<string | null>(null)
  const inputRef = useRef<HTMLInputElement>(null)
  const pickCount = useRef(0)

  const clear = () => {
    pickCount.current++
    setOwnFile(null)
    setError(null)
    if (inputRef.current) inputRef.current.value = ''
    onFileSelect?.(null)
  }

  const refuse = (reason: string) => {
    setError(reason)
    if (inputRef.current) inputRef.current.value = ''
  }

  const pick = async (candidate: File | null) => {
    if (!candidate) {
      clear()
      return
    }
    const attempt = ++pickCount.current
    if (candidate.size > maxBytes) {
      const mb = Math.round(maxBytes / (1024 * 1024))
      refuse(`File exceeds the ${mb} MB limit. Choose a smaller file.`)
      return
    }
    const check = await validateUpload(candidate, kinds)
    // A newer pick replaced this one while its bytes were being read
    if (attempt !== pickCount.current) return
    if (!check.ok) {
      refuse(check.reason)
      return
    }
    setError(null)
    setOwnFile(check.file)
    onFileSelect?.(check.file)
  }

  return (
    <div className="space-y-2">
      <div
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => {
          e.preventDefault()
          if (e.dataTransfer.files[0]) void pick(e.dataTransfer.files[0])
        }}
        className="flex flex-col items-center gap-2 rounded-lg border-2 border-dashed border-line bg-surface-muted px-6 py-8 text-center"
      >
        <UploadCloud className="size-6 text-action" />
        <p className="text-sm text-ink">
          {file ? (
            <span className="inline-flex flex-wrap items-center justify-center gap-2">
              <span className="font-medium text-ink">{file.name}</span>
              <Button type="button" variant="secondary" size="sm" onClick={() => inputRef.current?.click()}>
                Replace
              </Button>
              <Button type="button" variant="secondary" size="sm" onClick={clear} aria-label="Remove selected file">
                <X className="size-3.5" /> Remove
              </Button>
            </span>
          ) : (
            <>
              Drag and drop files here or{' '}
              <Button type="button" onClick={() => inputRef.current?.click()} size="sm">
                Choose Files
              </Button>
            </>
          )}
        </p>
        <p className="text-xs text-ink-soft">{hint}</p>
        <input
          ref={inputRef}
          type="file"
          accept={acceptFor(kinds)}
          className="hidden"
          onChange={(e) => void pick(e.target.files?.[0] ?? null)}
        />
      </div>
      {error && (
        <p role="alert" className="text-xs text-danger">
          {error}
        </p>
      )}
    </div>
  )
}
