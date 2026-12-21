import { useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { AddedNote, CreateSection } from '@/components/ui/CreateSection'
import { Checkbox } from '@/components/ui/Toggles'
import { useKept } from '@/components/ui/usePresence'
import { inputClass, labelClass } from '@/lib/formStyles'
import { volunteerRoles, type StoredTeamMember, type VolunteerRole } from '@/lib/teamMembers'
import { archiveTeamMember, createTeamMember, deleteTeamMember, fullNameProblem } from '@/lib/teamMemberActions'

/**
 * Add a missing team member while picking one (an owner, a reviewer). The select's Create row
 * opens an inline section with the typed name, roles and county; saving adds and chooses the
 * member, and Undo removes them and restores the earlier choice. Render `section` and `note`.
 */
export function useAddTeamMember({ current, choose, by = 'id' }: { current: string; choose: (value: string) => void; by?: 'id' | 'name' }) {
  const queryClient = useQueryClient()
  const [draft, setDraft] = useState<{ name: string; roles: VolunteerRole[]; county: string } | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  // what the fields show: the last draft, kept while the section folds shut
  const shown = useKept(draft)
  const [added, setAdded] = useState<{ member: StoredTeamMember; previous: string } | null>(null)

  const valueOf = (m: StoredTeamMember) => (by === 'id' ? m.id : m.name)

  const onCreate = (name: string) => {
    setError(null)
    setDraft({ name, roles: [], county: '' })
  }

  const create = async () => {
    if (!draft) return
    const problem = fullNameProblem(draft.name)
    setError(problem)
    if (problem) return
    setBusy(true)
    try {
      const member = await createTeamMember({
        name: draft.name.trim().replace(/\s+/g, ' '),
        roles: volunteerRoles.filter((r) => draft.roles.includes(r)),
        county: draft.county.trim() || null,
        since: null,
        onLeave: false,
        activeUntil: null,
      })
      void queryClient.invalidateQueries()
      setAdded({ member, previous: current })
      choose(valueOf(member))
      setDraft(null)
    } catch {
      setError('This member could not be added. Try again.')
    } finally {
      setBusy(false)
    }
  }

  const undo = async () => {
    if (!added) return
    // The store deletes only archived members, so undo archives the new one first.
    const archived = await archiveTeamMember(added.member, 'Added by mistake')
    await deleteTeamMember(archived)
    void queryClient.invalidateQueries()
    choose(added.previous)
    setAdded(null)
  }

  const toggleRole = (role: VolunteerRole) =>
    setDraft((d) => d && { ...d, roles: d.roles.includes(role) ? d.roles.filter((r) => r !== role) : [...d.roles, role] })

  const section = (
    <CreateSection
      open={draft !== null}
      title="New team member"
      createLabel="Add team member"
      busy={busy}
      error={error}
      onCreate={() => void create()}
      onCancel={() => setDraft(null)}
    >
      <label className="block space-y-1.5">
        <span className={labelClass}>Full name</span>
        <input
          className={inputClass}
          value={shown?.name ?? ''}
          onChange={(e) => {
            setError(null)
            setDraft((d) => d && { ...d, name: e.target.value })
          }}
          aria-invalid={error ? true : undefined}
        />
      </label>
      <div className="space-y-1.5">
        <span className={labelClass}>Volunteer roles</span>
        <div className="flex flex-wrap gap-4">
          {volunteerRoles.map((role) => (
            <Checkbox key={role} checked={shown?.roles.includes(role) ?? false} onChange={() => toggleRole(role)} label={role} />
          ))}
        </div>
      </div>
      <label className="block space-y-1.5">
        <span className={labelClass}>County</span>
        <input className={inputClass} value={shown?.county ?? ''} onChange={(e) => setDraft((d) => d && { ...d, county: e.target.value })} />
      </label>
    </CreateSection>
  )

  return {
    onCreate,
    createLabel: (typed: string) => <>Add &ldquo;{typed}&rdquo; as a team member</>,
    section,
    note: added && !draft ? <AddedNote label={added.member.name} onUndo={() => void undo()} /> : null,
  }
}
