import type { FamilyMember } from '@/lib/familyTypes'

export function MemberSummaryCard({ member }: { member: FamilyMember }) {
  return (
    <div className="flex items-center gap-3 rounded-lg border border-line bg-surface-muted px-4 py-3">
      <span
        className={`flex size-10 shrink-0 items-center justify-center rounded-full text-sm font-bold ${
          member.avatarColor ?? 'bg-blue-100 text-blue-700'
        }`}
      >
        {member.initials}
      </span>
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-2">
          <p className="text-sm font-semibold text-ink">{member.name}</p>
          <span className="rounded-md bg-action/10 px-2 py-0.5 text-xs font-medium text-action">
            {member.relationship}
          </span>
        </div>
        <p className="text-xs text-ink-soft">
          Occupation: {member.occupation ?? '—'}
          {member.phone && <>&nbsp;&middot;&nbsp; Phone: {member.phone}</>}
        </p>
      </div>
    </div>
  )
}
