import { Users } from 'lucide-react'
import type { FamilyMember } from '@/lib/familyTypes'
import { Button } from '@/components/ui/Button'

interface Props {
  member: FamilyMember
  /** include Added By / Date Added + footer button (used on the Add/Edit Member page) */
  variant?: 'note' | 'edit'
  onViewAll?: () => void
}

export function FamilyMemberSummaryCard({ member, variant = 'note', onViewAll }: Readonly<Props>) {
  const rows: [string, string | undefined][] =
    variant === 'edit'
      ? [
          ['Full Name', member.name],
          ['Relationship', member.relationship],
          ['Occupation', member.occupation],
          ['Phone Number', member.phone],
          ['Employment Status', member.employmentStatus],
          ['Monthly Income', member.monthlyIncome],
          ['Education Level', member.educationLevel],
          ['Added By', member.addedBy],
          ['Date Added', member.dateAdded],
        ]
      : [
          ['Relationship', member.relationship],
          ['Date of Birth', member.dob],
          ['Age', member.age ? `${member.age} years` : undefined],
          ['Occupation', member.occupation],
          ['Employment Status', member.employmentStatus],
          ['Phone Number', member.phone],
          ['Education Level', member.educationLevel],
          ['Monthly Income', member.monthlyIncome],
        ]

  return (
    <div className="rounded-xl border border-line bg-surface p-4">
      <div className="mb-4 flex items-center gap-2.5">
        <span aria-hidden="true" className="flex size-8 items-center justify-center rounded-lg bg-action/10 text-action">
          <Users className="size-4" />
        </span>
        <h2 className="text-sm font-semibold text-ink">Family Member Summary</h2>
      </div>

      {variant === 'note' && (
        <div className="mb-4 flex items-center gap-3">
          <span
            className={`flex size-10 shrink-0 items-center justify-center rounded-full text-sm font-bold ${
              member.avatarColor ?? 'bg-blue-100 text-blue-700'
            }`}
          >
            {member.initials}
          </span>
          <div>
            <p className="text-sm font-semibold text-ink">{member.name}</p>
            <span className="rounded-md bg-action/10 px-2 py-0.5 text-xs font-medium text-action">
              {member.relationship}
            </span>
          </div>
        </div>
      )}

      <dl className="space-y-2.5">
        {rows.map(([label, value]) => (
          <div key={label} className="flex items-center justify-between gap-3 text-xs">
            <dt className="text-ink-soft">{label}</dt>
            <dd className="text-right font-medium tabular-nums text-ink">{value ?? '—'}</dd>
          </div>
        ))}
      </dl>

      {variant === 'edit' && (
        <Button
          onClick={onViewAll} className="mt-5 w-full"
        >
          View All Family Members
        </Button>
      )}
    </div>
  )
}
