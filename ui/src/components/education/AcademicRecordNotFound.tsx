import { ArrowLeft } from 'lucide-react'
import { useNavigate } from 'react-router-dom'
import { Button } from '@/components/ui/Button'
import { isServerApiMode } from '@/lib/apiMode'
import { educationHref } from '@/features/education/educationRecords'

/** The server keeps records under their student, so an address without one can never be answered. */
export function AcademicRecordNotFound({ beneficiaryId }: Readonly<{ beneficiaryId: string | undefined }>) {
  const navigate = useNavigate()
  return (
    <div className="mx-auto max-w-3xl space-y-4 rounded-xl border border-line bg-surface p-6">
      <Button onClick={() => navigate(beneficiaryId ? educationHref(beneficiaryId) : '/education')} variant="link">
        <ArrowLeft className="size-4" /> Back to Education
      </Button>
      <h1 className="text-xl font-bold text-ink">Academic record not found</h1>
      <p className="text-sm text-ink-soft">
        {isServerApiMode && !beneficiaryId
          ? 'This address does not say which student the record belongs to. Choose the student under Education and open the record there.'
          : 'This academic record may have been corrected or removed since, or belongs to a different beneficiary. Open the latest one from the education tab.'}
      </p>
    </div>
  )
}
