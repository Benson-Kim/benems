import { useState } from 'react'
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

  // Clear the form whenever the modal is dismissed, by way of either path,
  // so it always opens fresh next time (no effect needed).
  const reset = () => {
    setFile(null)
    setName('')
    setCategory('Termly Report')
  }

  const handleClose = () => {
    reset()
    onClose()
  }

  return (
    <Modal
      open={open}
      onClose={handleClose}
      title="Upload Education Document"
      footer={
        <>
          <Button variant="secondary" onClick={handleClose}>Cancel</Button>
          <Button
            variant="primary"
            disabled={!file || !name.trim()}
            onClick={() => {
              if (!file) return
              onUpload({ file, name, category })
              reset()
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
          <label className={labelClass}>
            File <span className="text-brand-red">*</span>
          </label>
          <AttachmentsDropzone
            onFileSelect={setFile}
            hint="Accepted formats: PDF, JPG, PNG  |  Maximum file size: 10MB"
          />
        </div>

        <div className="space-y-1.5">
          <label className={labelClass}>
            Document Name <span className="text-brand-red">*</span>
          </label>
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="E.g. Form 2 Term 1 Termly Report 2025"
            className={inputClass}
          />
        </div>

        <div className="space-y-1.5">
          <label className={labelClass}>
            Category <span className="text-brand-red">*</span>
          </label>
          <Select value={category} onChange={(v) => setCategory(v as EducationDocumentCategory)}>
            {categories.map((c) => (
              <option key={c} value={c}>{c}</option>
            ))}
          </Select>
        </div>
      </div>
    </Modal>
  )
}
