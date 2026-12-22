import { describe, expect, it } from 'vitest'
import { archiveTeamMember, createTeamMember, fullNameProblem, memberHolds, restoreTeamMember, updateTeamMember } from './teamMemberActions'
import { caseOwnerChoices, statusOf, teamMemberStore } from './teamMembers'

describe('teamMemberActions', () => {
  it('validates first and last name', () => {
    expect(fullNameProblem('')).not.toBeNull()
    expect(fullNameProblem('Grace')).not.toBeNull()
    expect(fullNameProblem('Grace Wanjiku')).toBeNull()
  })

  it('still reports current duties held by an archived team member', () => {
    const member = teamMemberStore.get('TM-01')
    expect(member).toBeDefined()
    const archived = teamMemberStore.archive(member!.id, member!.version, 'Test archive')
    try {
      const holds = memberHolds(archived, '2026-06-01')
      expect(holds.some((h) => h.includes('current duty'))).toBe(true)
    } finally {
      teamMemberStore.restore(archived.id, archived.version)
    }
  })

  it('normalizes blank dates to null and rejects activeUntil before since', async () => {
    await expect(
      createTeamMember({
        name: 'Jane Doe',
        roles: ['Mentor'],
        county: 'Nairobi',
        since: '2026-06-01',
        activeUntil: '2026-05-01',
        onLeave: false,
      }),
    ).rejects.toThrow('Active until cannot be before the date they joined.')

    const created = await createTeamMember({
      name: '  Jane   Doe  ',
      roles: ['Tutor', 'Mentor', 'Tutor'],
      county: '  ',
      since: '',
      activeUntil: '   ',
      onLeave: false,
    })
    try {
      expect(created.name).toBe('Jane Doe')
      expect(created.roles).toEqual(['Mentor', 'Tutor'])
      expect(created.county).toBeNull()
      expect(created.since).toBeNull()
      expect(created.activeUntil).toBeNull()
      expect(statusOf(created, '2026-12-22')).toBe('Active')
    } finally {
      const archived = teamMemberStore.archive(created.id, created.version, 'Test cleanup')
      teamMemberStore.remove(archived.id, archived.version)
    }
  })

  it('excludes on-leave case owners from new-case choices while keeping an already-assigned owner', async () => {
    const created = await createTeamMember({
      name: 'Amina Hassan',
      roles: ['Case Owner'],
      county: 'Nairobi',
      since: '2026-01-01',
      activeUntil: null,
      onLeave: true,
    })
    try {
      expect(caseOwnerChoices('', '2026-12-22')).not.toContain('Amina Hassan')
      expect(caseOwnerChoices('Amina Hassan', '2026-12-22')).toContain('Amina Hassan')
    } finally {
      const archived = teamMemberStore.archive(created.id, created.version, 'Test cleanup')
      teamMemberStore.remove(archived.id, archived.version)
    }
  })

  it('reports open tasks where the member is a collaborator so deletion cannot leave dangling collaborator IDs', () => {
    const member = teamMemberStore.get('TM-06')
    expect(member).toBeDefined()
    const holds = memberHolds(member!, '2026-06-01')
    expect(holds.some((h) => h.includes('open task as collaborator'))).toBe(true)
  })

  it('reports graduate follow-ups and mission retreat session ownership in memberHolds', () => {
    const vol = teamMemberStore.get('VOL-002')
    expect(vol).toBeDefined()
    expect(memberHolds(vol!, '2026-06-01').some((h) => h.includes('graduate follow-up'))).toBe(true)

    const facilitator = teamMemberStore.get('TM-05')
    expect(facilitator).toBeDefined()
    expect(memberHolds(facilitator!, '2026-06-01').some((h) => h.includes('event'))).toBe(true)
  })

  it('prevents duplicate active member names across create, update, and restore', async () => {
    await expect(
      createTeamMember({
        name: 'grace  wanjiku',
        roles: ['Case Owner'],
        county: 'Kiambu',
        since: null,
        activeUntil: null,
        onLeave: false,
      }),
    ).rejects.toThrow('already on the current list')

    const created = await createTeamMember({
      name: 'Wanjiru Njoroge',
      roles: ['Mentor'],
      county: 'Nairobi',
      since: null,
      activeUntil: null,
      onLeave: false,
    })
    let replacement: typeof created | null = null
    try {
      await expect(
        updateTeamMember(created, {
          name: 'Grace Wanjiku',
          roles: ['Mentor'],
          county: 'Nairobi',
          since: null,
          activeUntil: null,
          onLeave: false,
        }),
      ).rejects.toThrow('already on the current list')

      const archived = await archiveTeamMember(created, 'Left programme')
      replacement = await createTeamMember({
        name: 'Wanjiru Njoroge',
        roles: ['Tutor'],
        county: 'Nairobi',
        since: null,
        activeUntil: null,
        onLeave: false,
      })
      await expect(restoreTeamMember(archived)).rejects.toThrow('already on the current list')
    } finally {
      if (replacement) {
        const repArch = teamMemberStore.archive(replacement.id, replacement.version, 'Test cleanup')
        teamMemberStore.remove(repArch.id, repArch.version)
      }
      const latest = teamMemberStore.get(created.id)
      if (latest) {
        const finalArch = latest.archivedAt ? latest : teamMemberStore.archive(latest.id, latest.version, 'Test cleanup')
        teamMemberStore.remove(finalArch.id, finalArch.version)
      }
    }
  })
})
