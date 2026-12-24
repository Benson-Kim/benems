import { useSearchParams } from 'react-router-dom'
import { BeneficiaryFinder } from '@/components/beneficiary/BeneficiaryFinder'
import { BeneficiaryNotFound } from '@/components/beneficiary/BeneficiaryNotFound'
import { BeneficiaryRecordHeader } from '@/components/beneficiary/BeneficiaryRecordHeader'
import { BeneficiaryRecords } from '@/components/beneficiary/BeneficiaryRecords'
import { Button } from '@/components/ui/Button'
import { canReadBeneficiaryVia } from '@/lib/authContext'
import { beneficiaryStore } from '@/lib/beneficiaryList'
import { useBeneficiaryHeader, useIsBeneficiaryArchived } from '@/lib/beneficiaryProfileStore'
import { EducationTab } from './EducationTab'

function StudentEducation({ beneficiaryId }: Readonly<{ beneficiaryId: string }>) {
  const header = useBeneficiaryHeader(beneficiaryId)
  const archived = useIsBeneficiaryArchived(beneficiaryId)
  const beneficiary = beneficiaryStore.get(beneficiaryId)
  if (!beneficiary || !canReadBeneficiaryVia(['Education'], beneficiaryId)) return <BeneficiaryNotFound id={beneficiaryId} />
  return (
    <div className="space-y-6">
      <BeneficiaryRecordHeader beneficiaryId={beneficiaryId} header={header} />
      <EducationTab beneficiaryId={beneficiaryId} beneficiaryName={beneficiary.name} readOnly={archived} />
    </div>
  )
}

/** One student's terms at a time, for staff who see education but not whole beneficiary records. */
export function ServerEducation() {
  const [searchParams, setSearchParams] = useSearchParams()
  const beneficiaryId = searchParams.get('beneficiary')?.trim() ?? ''
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-ink">Education</h1>
          <p className="text-sm text-ink-soft">Find a student to see or record their terms and observations.</p>
        </div>
        {beneficiaryId && <Button onClick={() => setSearchParams({})}>Find another student</Button>}
      </div>
      {beneficiaryId ? (
        <BeneficiaryRecords key={beneficiaryId} part="education" beneficiaryId={beneficiaryId}>
          <StudentEducation beneficiaryId={beneficiaryId} />
        </BeneficiaryRecords>
      ) : (
        <BeneficiaryFinder label="Find a student" onPick={(b) => setSearchParams({ beneficiary: b.id })} />
      )}
    </div>
  )
}
