import { useRef, useState } from 'react'
import { UploadCloud } from 'lucide-react'

interface Props {
  onFileSelect?: (file: File | null) => void
  accept?: string
  hint?: string
}

export function AttachmentsDropzone({ onFileSelect, accept, hint = 'Accepted formats: PDF, JPG, PNG  |  Maximum file size: 10MB' }: Props) {
  const [file, setFile] = useState<File | null>(null)
  const inputRef = useRef<HTMLInputElement>(null)

  const set = (f: File | null) => {
    setFile(f)
    onFileSelect?.(f)
  }

  return (
    <div
      onDragOver={(e) => e.preventDefault()}
      onDrop={(e) => {
        e.preventDefault()
        if (e.dataTransfer.files[0]) set(e.dataTransfer.files[0])
      }}
      className="flex flex-col items-center gap-2 rounded-lg border-2 border-dashed border-line bg-surface-muted px-6 py-8 text-center"
    >
      <UploadCloud className="size-6 text-action" />
      <p className="text-sm text-ink">
        {file ? (
          <span className="font-medium text-ink">{file.name}</span>
        ) : (
          <>
            Drag and drop files here or{' '}
            <button
              type="button"
              onClick={() => inputRef.current?.click()}
              className="rounded-md border border-line bg-surface px-2.5 py-1 text-sm font-medium text-ink hover:bg-surface-muted"
            >
              Choose Files
            </button>
          </>
        )}
      </p>
      <p className="text-xs text-ink-soft">{hint}</p>
      <input ref={inputRef} type="file" accept={accept} className="hidden" onChange={(e) => set(e.target.files?.[0] ?? null)} />
    </div>
  )
}
