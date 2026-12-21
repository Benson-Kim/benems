import { useRef, useState } from 'react'
import { UploadCloud, X } from 'lucide-react'
import { Button } from '@/components/ui/Button'

const DEFAULT_ACCEPT = '.pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png'
const DEFAULT_MAX_BYTES = 10 * 1024 * 1024

interface Props {
  file?: File | null
  onFileSelect?: (file: File | null) => void
  accept?: string
  maxBytes?: number
  hint?: string
}

function matchesAccept(file: File, accept: string): boolean {
  const tokens = accept
    .split(',')
    .map((t) => t.trim().toLowerCase())
    .filter(Boolean)
  if (tokens.length === 0) return true
  const extTokens = tokens.filter((t) => t.startsWith('.'))
  const mimeTokens = tokens.filter((t) => !t.startsWith('.'))
  const mime = file.type.toLowerCase()
  const name = file.name.toLowerCase()

  const extOk = extTokens.length === 0 || extTokens.some((token) => name.endsWith(token))
  const mimeOk =
    mimeTokens.length === 0 ||
    !mime ||
    mimeTokens.some((token) => (token.endsWith('/*') ? mime.startsWith(token.slice(0, -1)) : mime === token))

  if (extTokens.length > 0 && mimeTokens.length > 0) return extOk && mimeOk
  return extTokens.length > 0 ? extOk : Boolean(mime) && mimeOk
}

export function AttachmentsDropzone({
  file: controlledFile,
  onFileSelect,
  accept = DEFAULT_ACCEPT,
  maxBytes = DEFAULT_MAX_BYTES,
  hint = 'Accepted formats: PDF, JPG, PNG  |  Maximum file size: 10MB',
}: Readonly<Props>) {
  const [ownFile, setOwnFile] = useState<File | null>(controlledFile ?? null)
  const file = controlledFile !== undefined ? controlledFile : ownFile
  const [error, setError] = useState<string | null>(null)
  const inputRef = useRef<HTMLInputElement>(null)

  const clear = () => {
    setOwnFile(null)
    setError(null)
    if (inputRef.current) inputRef.current.value = ''
    onFileSelect?.(null)
  }

  const pick = (candidate: File | null) => {
    if (!candidate) {
      clear()
      return
    }
    if (candidate.size <= 0) {
      setError('This file is empty. Choose a valid file.')
      if (inputRef.current) inputRef.current.value = ''
      return
    }
    if (candidate.size > maxBytes) {
      const mb = Math.round(maxBytes / (1024 * 1024))
      setError(`File exceeds the ${mb} MB limit. Choose a smaller file.`)
      if (inputRef.current) inputRef.current.value = ''
      return
    }
    if (!matchesAccept(candidate, accept)) {
      setError(
        accept === DEFAULT_ACCEPT
          ? 'Unsupported file format. Upload a PDF, JPG, or PNG file.'
          : 'Unsupported file format. Choose an accepted file type.',
      )
      if (inputRef.current) inputRef.current.value = ''
      return
    }
    setError(null)
    setOwnFile(candidate)
    onFileSelect?.(candidate)
  }

  return (
    <div className="space-y-2">
      <div
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => {
          e.preventDefault()
          if (e.dataTransfer.files[0]) pick(e.dataTransfer.files[0])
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
          accept={accept}
          className="hidden"
          onChange={(e) => pick(e.target.files?.[0] ?? null)}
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
