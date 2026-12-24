import { useState } from 'react'
import { RowAction } from '@/components/ui/RecordActions'
import type { Column } from '@/components/ui/Table'
import type { MenuItem } from '@/components/ui/Menu'
import type { TeamMember } from '../api/types'
import { useTeamAccess } from '../hooks/useTeamAccess'
import { useTeamMemberMutations } from '../hooks/useTeamMemberMutations'
import type { VolunteerRole } from '../model/enums'
import {
  confirmArchiveMember,
  confirmDeleteMember,
  confirmRestoreMember,
  confirmUnlinkAccount,
  type Confirmation,
} from '../model/viewModels'
import { AccountLinkModal } from './AccountLinkModal'
import { ConfirmActionDialog } from './ConfirmActionDialog'
import { MemberFormDrawer } from './MemberFormDrawer'
import { SavedNote } from './parts'

type Step = 'archive' | 'restore' | 'unlink' | 'delete'

const confirmations: Record<Step, (member: TeamMember) => Confirmation> = {
  archive: confirmArchiveMember,
  restore: confirmRestoreMember,
  unlink: confirmUnlinkAccount,
  delete: confirmDeleteMember,
}

interface MemberAction {
  label: string
  run: () => void
  danger?: boolean
}

/**
 * Everything a list of members lets a person do to one of them: the actions column, the row menu, the dialogs
 * and the note that says it was saved. Render `overlays` and `note` once.
 */
export function useMemberActions(defaultRoles?: readonly VolunteerRole[]) {
  const access = useTeamAccess()
  const { form, archive, restore, unlinkAccount, remove } = useTeamMemberMutations()
  const [note, setNote] = useState<string | null>(null)
  const [editing, setEditing] = useState<TeamMember | 'new' | null>(null)
  const [linking, setLinking] = useState<TeamMember | null>(null)
  // The record as it was when the question was asked: that version is the one the answer applies to.
  const [asking, setAsking] = useState<{ step: Step; member: TeamMember } | null>(null)

  const ask = (step: Step, member: TeamMember) => () => {
    form.clear()
    setNote(null)
    setAsking({ step, member })
  }

  const actionsFor = (member: TeamMember): MemberAction[] => {
    const canManage = access.canManageMembers
    const isArchived = member.archived_at !== null
    const actions: (MemberAction | false)[] = [
      canManage && !isArchived && { label: 'Edit', run: () => setEditing(member) },
      canManage && !isArchived && { label: 'Archive', run: ask('archive', member) },
      canManage && isArchived && { label: 'Restore', run: ask('restore', member) },
      access.canLinkAccounts && !isArchived && !member.has_login && { label: 'Link account', run: () => setLinking(member) },
      access.canLinkAccounts && member.has_login && { label: 'Unlink account', run: ask('unlink', member) },
      access.canDeleteMembers && isArchived && { label: 'Delete', danger: true, run: ask('delete', member) },
    ]
    return actions.filter((action) => action !== false)
  }

  const finish = (text: string) => () => {
    setAsking(null)
    setNote(text)
  }

  const confirm = (reason: string) => {
    if (!asking) return
    const { step, member } = asking
    if (step === 'archive') archive(member, reason, finish(`${member.name} is archived.`))
    if (step === 'restore') restore(member, finish(`${member.name} is back on the current list.`))
    if (step === 'unlink') unlinkAccount(member, finish(`${member.name} has no linked account any more.`))
    if (step === 'delete') remove(member, finish(`${member.name} is deleted.`))
  }

  const column: Column<TeamMember> = {
    header: 'Actions',
    accessor: (member) => (
      <div className="flex gap-1">
        {actionsFor(member).map((action) => (
          <RowAction key={action.label} label={action.label} danger={action.danger} disabled={form.busy} onClick={action.run} />
        ))}
      </div>
    ),
  }

  const overlays = (
    <>
      {editing && (
        <MemberFormDrawer
          key={editing === 'new' ? 'new' : editing.id}
          row={editing === 'new' ? null : editing}
          defaultRoles={defaultRoles}
          onClose={() => setEditing(null)}
          onSaved={(saved) => {
            setNote(editing === 'new' ? `${saved.name} is added.` : `${saved.name} is saved.`)
            setEditing(null)
          }}
        />
      )}
      {linking && (
        <AccountLinkModal
          key={linking.id}
          member={linking}
          onClose={() => setLinking(null)}
          onLinked={(saved) => {
            setLinking(null)
            setNote(`${saved.name} has a linked account.`)
          }}
        />
      )}
      <ConfirmActionDialog
        asking={asking && confirmations[asking.step](asking.member)}
        form={form}
        onConfirm={confirm}
        onClose={() => setAsking(null)}
      />
      {form.modal}
    </>
  )

  const hasActions = access.canManageMembers || access.canLinkAccounts || access.canDeleteMembers
  return {
    canAdd: access.canManageMembers,
    add: () => {
      setNote(null)
      setEditing('new')
    },
    columns: hasActions ? [column] : [],
    rowMenu: hasActions
      ? (member: TeamMember): MenuItem[] =>
          actionsFor(member).map(({ label, run, danger }) => ({ label, onClick: run, variant: danger ? 'danger' : 'default', disabled: form.busy }))
      : undefined,
    note: <SavedNote message={note} />,
    overlays,
  }
}
