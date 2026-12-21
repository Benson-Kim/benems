import { useState } from 'react'
import type { Column } from '@/components/ui/Table'
import { ArchiveRecordModal, DeleteRecordModal, RowAction } from '@/components/ui/RecordActions'
import { TeamMemberForm } from '@/components/ui/TeamMemberForm'
import { ActionNotice } from '@/components/ui/ActionNotice'
import { useRecordAction } from '@/components/ui/useRecordAction'
import { teamMemberStore, type StoredTeamMember, type VolunteerRole } from '@/lib/teamMembers'
import { archiveTeamMember, deleteTeamMember, restoreTeamMember, type MemberRef } from '@/lib/teamMemberActions'

export function useTeamMemberCrud<T extends MemberRef>(archived: boolean, defaultRoles?: VolunteerRole[]) {
  const [form, setForm] = useState<{ member?: StoredTeamMember } | null>(null)
  const [deleting, setDeleting] = useState<T | null>(null)
  const [archiving, setArchiving] = useState<T | null>(null)
  const { notice, setNotice, act } = useRecordAction(
    'This member changed since the list loaded. The list is now up to date, so try again.',
  )

  const edit = (m: T) => {
    const member = teamMemberStore.get(m.id)
    if (member) setForm({ member })
    else setNotice({ tone: 'alert', text: `${m.name} is no longer on the list. Reload the page to see the latest.` })
  }

  const column: Column<T> = {
    header: 'Actions',
    accessor: (m) =>
      archived ? (
        <div className="flex gap-1">
          <RowAction label="Restore" onClick={() => act(() => restoreTeamMember(m), `${m.name} is restored to the current list.`)} />
          <RowAction label="Delete" danger onClick={() => setDeleting(m)} />
        </div>
      ) : (
        <div className="flex gap-1">
          <RowAction label="Edit" onClick={() => edit(m)} />
          <RowAction label="Archive" onClick={() => setArchiving(m)} />
        </div>
      ),
  }

  const overlays = (
    <>
      {form && (
        <TeamMemberForm
          member={form.member}
          defaultRoles={defaultRoles}
          onClose={() => setForm(null)}
          onSaved={(saved) => {
            setForm(null)
            setNotice({ tone: 'status', text: form.member ? `${saved.name} is saved.` : `${saved.name} is added as ${saved.id}.` })
          }}
        />
      )}
      <ArchiveRecordModal
        record={archiving}
        onClose={() => setArchiving(null)}
        onConfirm={(m, reason) => void act(() => archiveTeamMember(m, reason), `${m.name} is archived.`, { run: (r) => restoreTeamMember(r), done: `${m.name} is restored to the current list.` })}
      />
      <DeleteRecordModal
        record={deleting}
        onClose={() => setDeleting(null)}
        onConfirm={(m) => void act(() => deleteTeamMember(m), `${m.name} is deleted.`)}
      />
    </>
  )

  return { column, overlays, notice: <ActionNotice notice={notice} />, add: () => setForm({}) }
}
