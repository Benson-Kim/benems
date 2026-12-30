import { useEffect, useId, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { AddedNote, CreateSection } from '@/components/ui/CreateSection'
import { Checkbox } from '@/components/ui/Toggles'
import { useKept } from '@/components/ui/usePresence'
import { UserFacingError } from '@/lib/errors'
import { inputClass, labelClass } from '@/lib/formStyles'
import { ConflictError } from '@/lib/mockStore'
import { canDeleteRosterMember, canManageRoster } from '@/lib/teamAccess'
import { useSignedInUser } from '@/lib/session'
import { volunteerRoles, type StoredTeamMember, type VolunteerRole } from '@/lib/teamMembers'
import { archiveTeamMember, createTeamMember, deleteTeamMember, fullNameProblem } from '@/lib/teamMemberActions'

/**
 * Add a missing team member while picking one (an owner, a reviewer). The select's Create row
 * opens an inline section with the typed name, roles and county; saving adds and chooses the
 * member, and Undo removes them and restores the earlier choice. Render `section` and `note`.
 */
export function useAddTeamMember({ current, choose, by = 'id' }: { current: string; choose: (value: string) => void; by?: 'id' | 'name' }) {
  const queryClient = useQueryClient()
  const user = useSignedInUser()
  const canManageTeam = canManageRoster(user)
  const canDeleteMember = canDeleteRosterMember(user)
  const rolesId = useId()
  const [draft, setDraft] = useState<{ name: string; roles: VolunteerRole[]; county: string } | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [undoError, setUndoError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const busyRef = useRef(false)
  const mountedRef = useRef(true)
  const currentRef = useRef(current)
  const chooseRef = useRef(choose)
  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
    }
  }, [])
  useEffect(() => {
    currentRef.current = current
    chooseRef.current = choose
  }, [current, choose])
  // what the fields show: the last draft, kept while the section folds shut
  const shown = useKept(draft)
  const [added, setAdded] = useState<{ member: StoredTeamMember; previous: string } | null>(null)

  const valueOf = (m: StoredTeamMember) => (by === 'id' ? m.id : m.name)

  const onCreate = (name: string) => {
    if (busyRef.current) return 'Wait a moment for the previous change to finish.'
    setError(null)
    setDraft({ name, roles: [], county: '' })
  }

  const create = async () => {
    if (!draft || busyRef.current) return
    const problem = fullNameProblem(draft.name)
    setError(problem)
    if (problem) return
    busyRef.current = true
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
      if (!mountedRef.current) return
      setUndoError(null)
      setAdded({ member, previous: currentRef.current })
      chooseRef.current(valueOf(member))
      setDraft(null)
    } catch (err) {
      if (mountedRef.current) {
        setError(err instanceof UserFacingError ? err.message : 'This member could not be added. Try again.')
      }
    } finally {
      busyRef.current = false
      if (mountedRef.current) setBusy(false)
    }
  }

  const undo = async () => {
    if (!added || busyRef.current) return
    busyRef.current = true
    setBusy(true)
    setUndoError(null)
    let archivedNow = false
    try {
      // The store deletes only archived members, so undo archives the new one first.
      // Persist the archived record into state immediately so a retry skips archiving if delete fails.
      const archived = added.member.archivedAt
        ? added.member
        : await archiveTeamMember(added.member, 'Added by mistake')
      if (!added.member.archivedAt) {
        archivedNow = true
        if (mountedRef.current) {
          setAdded((prev) => (prev && prev.member.id === archived.id ? { ...prev, member: archived } : prev))
        }
      }
      // Without permanent-delete rights the undo stops at archiving, which already removes them from every picker.
      if (canDeleteMember) await deleteTeamMember(archived)
      void queryClient.invalidateQueries()
      if (!mountedRef.current) return
      if (currentRef.current === valueOf(added.member)) {
        chooseRef.current(added.previous)
      }
      setAdded(null)
    } catch (err) {
      if (err instanceof ConflictError) {
        void queryClient.invalidateQueries()
        if (mountedRef.current) {
          if (!err.current) {
            if (currentRef.current === valueOf(added.member)) {
              chooseRef.current(added.previous)
            }
            setAdded(null)
          } else {
            setUndoError('This team member was changed elsewhere, so adding them cannot be undone here.')
          }
        }
        return
      }
      if (archivedNow) void queryClient.invalidateQueries()
      if (mountedRef.current) {
        setUndoError(err instanceof UserFacingError ? err.message : 'Could not undo adding this member. Try again.')
      }
    } finally {
      busyRef.current = false
      if (mountedRef.current) setBusy(false)
    }
  }

  const toggleRole = (role: VolunteerRole) => {
    if (busyRef.current) return
    setDraft((d) => d && { ...d, roles: d.roles.includes(role) ? d.roles.filter((r) => r !== role) : [...d.roles, role] })
  }

  const section = (
    <CreateSection
      open={draft !== null}
      title="New team member"
      createLabel="Add team member"
      busy={busy}
      error={error}
      onCreate={() => void create()}
      onCancel={() => {
        if (!busyRef.current) setDraft(null)
      }}
    >
      <label className="block space-y-1.5">
        <span className={labelClass}>Full name</span>
        <input
          className={inputClass}
          value={shown?.name ?? ''}
          disabled={busy}
          onChange={(e) => {
            if (busyRef.current) return
            if (error) setError(null)
            setDraft((d) => d && { ...d, name: e.target.value })
          }}
          aria-invalid={error ? true : undefined}
        />
      </label>
      <div className="space-y-1.5">
        <span id={rolesId} className={labelClass}>Volunteer roles</span>
        <div role="group" aria-labelledby={rolesId} className="flex flex-wrap gap-4">
          {volunteerRoles.map((role) => (
            <Checkbox key={role} checked={shown?.roles.includes(role) ?? false} disabled={busy} onChange={() => toggleRole(role)} label={role} />
          ))}
        </div>
      </div>
      <label className="block space-y-1.5">
        <span className={labelClass}>County</span>
        <input
          className={inputClass}
          value={shown?.county ?? ''}
          disabled={busy}
          onChange={(e) => {
            if (busyRef.current) return
            setDraft((d) => d && { ...d, county: e.target.value })
          }}
        />
      </label>
    </CreateSection>
  )

  return {
    onCreate: canManageTeam ? onCreate : undefined,
    createLabel: canManageTeam ? (typed: string) => <>Add &ldquo;{typed}&rdquo; as a team member</> : undefined,
    section: canManageTeam ? section : null,
    note:
      canManageTeam && added && !draft ? (
        <>
          <AddedNote label={added.member.name} busy={busy} onUndo={() => void undo()} />
          {undoError && (
            <p role="alert" className="mt-1 text-[0.6875rem] text-danger">
              {undoError}
            </p>
          )}
        </>
      ) : null,
  }
}
