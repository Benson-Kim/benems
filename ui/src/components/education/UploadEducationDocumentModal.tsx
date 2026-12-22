import { useId, useState } from 'react'
import { UploadCloud } from 'lucide-react'
import { Modal } from '@/components/ui/Modal'
import { AttachmentsDropzone } from '@/components/family/AttachmentsDropzone'
import { inputClass, labelClass } from '@/lib/formStyles'
import type { EducationDocumentCategory } from '@/lib/educationTypes'
import { Button } from '@/components/ui/Button'
import { Select } from '@/components/ui/Select'

const categories: EducationDocumentCategory[] = ['Report Card', 'Termly Report', 'Certificate', 'Transcript', 'Other']

interface Props {
  open: boolean
  onClose: () => void
  onUpload: (data: { file: File; name: string; category: EducationDocumentCategory }) => void
}

export function UploadEducationDocumentModal({ open, onClose, onUpload }: Readonly<Props>) {
  const [file, setFile] = useState<File | null>(null)
  const [name, setName] = useState('')
  const [category, setCategory] = useState<EducationDocumentCategory>('Termly Report')
  const fieldId = useId()

  const [prevOpen, setPrevOpen] = useState(open)
  if (open !== prevOpen) {
    setPrevOpen(open)
    if (open) {
      setFile(null)
      setName('')
      setCategory('Termly Report')
    }
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Upload Education Document"
      footer={
        <>
          <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
          <Button
            type="button"
            variant="primary"
            disabled={!open || !file || !name.trim()}
            onClick={() => {
              const trimmed = name.trim()
              if (!open || !file || !trimmed) return
              onUpload({ file, name: trimmed, category })
            }}
          >
            <span className="flex items-center gap-2">
              <UploadCloud className="size-4" /> Upload Document
            </span>
          </Button>
        </>
      }
    >
      <div className="space-y-5">
        <div className="space-y-1.5">
          <p className={labelClass}>
            File <span className="text-brand-red">*</span>
          </p>
          <AttachmentsDropzone
            file={file}
            onFileSelect={setFile}
            hint="Accepted formats: PDF, JPG, PNG  |  Maximum file size: 10MB"
          />
        </div>

        <div className="space-y-1.5">
          <label htmlFor={`${fieldId}-name`} className={labelClass}>
            Document Name <span className="text-brand-red">*</span>
          </label>
          <input
            id={`${fieldId}-name`}
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="E.g. Form 2 Term 1 Termly Report 2025"
            className={inputClass}
          />
        </div>

        <div className="space-y-1.5">
          <label htmlFor={`${fieldId}-category`} className={labelClass}>
            Category <span className="text-brand-red">*</span>
          </label>
          <Select id={`${fieldId}-category`} value={category} onChange={(v) => setCategory(v as EducationDocumentCategory)}>
            {categories.map((c) => (
              <option key={c} value={c}>{c}</option>
            ))}
          </Select>
        </div>
      </div>
    </Modal>
  )
}
