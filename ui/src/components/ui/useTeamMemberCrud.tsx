import { useCallback, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import type { Column } from '@/components/ui/Table'
import { ArchiveRecordModal, DeleteRecordModal, RowAction } from '@/components/ui/RecordActions'
import { TeamMemberForm } from '@/components/ui/TeamMemberForm'
import { ActionNotice } from '@/components/ui/ActionNotice'
import { useRecordAction } from '@/components/ui/useRecordAction'
import { canDeleteRosterMember, canManageRoster } from '@/lib/teamAccess'
import { useSignedInUser } from '@/lib/session'
import { teamMemberStore, useTeamMembers, type StoredTeamMember, type VolunteerRole } from '@/lib/teamMembers'
import { archiveTeamMember, deleteTeamMember, restoreTeamMember, type MemberRef } from '@/lib/teamMemberActions'

export function useTeamMemberCrud<T extends MemberRef>(archived: boolean, defaultRoles?: readonly VolunteerRole[]) {
  useTeamMembers()
  const queryClient = useQueryClient()
  const user = useSignedInUser()
  const canManage = canManageRoster(user)
  const canDelete = canDeleteRosterMember(user)
  const [form, setForm] = useState<{ member?: StoredTeamMember } | null>(null)
  const [deleting, setDeleting] = useState<T | null>(null)
  const [archiving, setArchiving] = useState<T | null>(null)
  const [prevArchived, setPrevArchived] = useState(archived)
  const { notice, setNotice, act, busy } = useRecordAction(
    'This member changed since the list loaded. The list is now up to date, so try again.',
  )

  if (archived !== prevArchived) {
    setPrevArchived(archived)
    if (archived) {
      if (form?.member) setForm(null)
      if (archiving !== null) setArchiving(null)
    } else if (deleting !== null) {
      setDeleting(null)
    }
  }
  if (!canManage) {
    if (form !== null) setForm(null)
    if (archiving !== null) setArchiving(null)
    if (deleting !== null) setDeleting(null)
  }
  if (!canDelete && deleting !== null) setDeleting(null)

  const edit = (m: T) => {
    if (!canManage || busy) return
    const member = teamMemberStore.get(m.id)
    if (member && !member.archivedAt) setForm({ member })
    else {
      void queryClient.invalidateQueries()
      setNotice({ tone: 'alert', text: `${m.name} is no longer active on the list. The list has been refreshed.` })
    }
  }

  const add = useCallback(() => {
    if (canManage && !busy) setForm({})
  }, [canManage, busy])

  const startArchive = (m: T) => {
    if (canManage && !busy) setArchiving(m)
  }

  const startDelete = (m: T) => {
    if (canDelete && !busy) setDeleting(m)
  }

  const restore = (m: T) => {
    if (!canManage || busy) return
    void act(() => restoreTeamMember(m), `${m.name} is restored to the current list.`)
  }

  const column: Column<T> = {
    header: 'Actions',
    accessor: (m) =>
      !canManage ? null : archived ? (
        <div className="flex gap-1">
          <RowAction label="Restore" disabled={busy} onClick={() => restore(m)} />
          {canDelete && <RowAction label="Delete" danger disabled={busy} onClick={() => startDelete(m)} />}
        </div>
      ) : (
        <div className="flex gap-1">
          <RowAction label="Edit" disabled={busy} onClick={() => edit(m)} />
          <RowAction label="Archive" disabled={busy} onClick={() => startArchive(m)} />
        </div>
      ),
  }

  const overlays = (
    <>
      {canManage && form && (
        <TeamMemberForm
          key={form.member?.id ?? 'new'}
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
        record={canManage ? archiving : null}
        busy={busy}
        onClose={() => setArchiving(null)}
        refusal={notice?.tone === 'alert' ? notice.text : null}
        onConfirm={async (m, reason) => {
          if (!canManage) return false
          return act(() => archiveTeamMember(m, reason), `${m.name} is archived.`, { run: (r) => restoreTeamMember(r), done: `${m.name} is restored to the current list.` })
        }}
      />
      <DeleteRecordModal
        record={canDelete ? deleting : null}
        busy={busy}
        onClose={() => setDeleting(null)}
        onConfirm={(m) => {
          if (!canDelete) return
          void act(() => deleteTeamMember(m), `${m.name} is deleted.`)
        }}
      />
    </>
  )

  return { column, overlays, notice: <ActionNotice notice={notice} />, add, busy }
}
