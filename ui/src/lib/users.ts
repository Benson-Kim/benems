import { refreshAllStores } from './mockStore'
import type { Page } from './beneficiaryList'
import { canAccessSection } from './permissions'
import { roleDefinitions, roleNames, type RoleName } from './roleDefinitions'
import { signedInUser } from './session'
import { applySort, type SortState, type SortValue } from './sort'

export const userRoles = roleNames
export type UserRole = RoleName

export const userStatuses = ['Active', 'Invited', 'Suspended'] as const
export type UserStatus = (typeof userStatuses)[number]

export const userStatusStyles: Record<UserStatus, string> = {
  Active: 'bg-success/10 text-success',
  Invited: 'bg-action/10 text-action',
  Suspended: 'bg-danger/10 text-danger',
}

export interface UserRow {
  id: string
  name: string
  initials: string
  role: UserRole
  status: UserStatus
  lastSignIn: string | null
  twoStep: boolean
}

export interface RoleRow {
  name: UserRole
  description: string
  users: number
}

export interface UserQuery {
  search: string
  role: UserRole | 'all'
  status: UserStatus | 'all'
  page: number
  pageSize: number
  /** the whole list is ordered before it is paged */
  sort?: SortState | null
}

export interface UserSummary {
  total: number
  active: number
  administrators: number
  invited: number
  withoutTwoStep: number
}

const accounts: readonly UserRow[] = [
  { id: 'USR-001', name: 'Grace Wanjiku', initials: 'GW', role: 'Scholarship coordinator', status: 'Active', lastSignIn: '2025-04-24', twoStep: true },
  { id: 'USR-002', name: 'Daniel Otieno', initials: 'DO', role: 'Scholarship reviewer', status: 'Active', lastSignIn: '2025-04-22', twoStep: true },
  { id: 'USR-003', name: 'Samuel Kiptoo', initials: 'SK', role: 'School liaison', status: 'Active', lastSignIn: '2025-04-18', twoStep: false },
  { id: 'USR-004', name: 'Esther Mwangi', initials: 'EM', role: 'Event coordinator', status: 'Active', lastSignIn: '2025-04-25', twoStep: true },
  { id: 'USR-005', name: 'Peter Kamau', initials: 'PK', role: 'Leadership coordinator', status: 'Active', lastSignIn: '2025-04-25', twoStep: true },
  { id: 'USR-006', name: 'Faith Njeri', initials: 'FN', role: 'Access administrator', status: 'Active', lastSignIn: '2025-04-23', twoStep: true },
  { id: 'USR-007', name: 'John Mutua', initials: 'JM', role: 'Technical operator', status: 'Active', lastSignIn: '2025-03-30', twoStep: true },
  { id: 'USR-008', name: 'Lucy Achieng', initials: 'LA', role: 'Records steward', status: 'Active', lastSignIn: '2025-04-21', twoStep: false },
  { id: 'USR-009', name: 'Mary Wairimu', initials: 'MW', role: 'Mentor or survey coordinator', status: 'Invited', lastSignIn: null, twoStep: false },
  { id: 'USR-010', name: 'Paul Mutiso', initials: 'PM', role: 'Content editor', status: 'Suspended', lastSignIn: '2024-11-02', twoStep: false },
  { id: 'USR-011', name: 'Ann Wambui', initials: 'AW', role: 'Scholarship approver', status: 'Active', lastSignIn: '2025-04-15', twoStep: true },
]

export const staffByName = (name: string) => accounts.find((account) => account.name === name)

const userRows = [...accounts].sort((a, b) => a.name.localeCompare(b.name))

export async function fetchUserSummary(): Promise<UserSummary> {
  if (!canAccessSection(signedInUser, 'Users & Roles')) {
    return { total: 0, active: 0, administrators: 0, invited: 0, withoutTwoStep: 0 }
  }
  await refreshAllStores()
  const active = userRows.filter((u) => u.status === 'Active')
  return {
    total: userRows.length,
    active: active.length,
    administrators: active.filter((u) => u.role === 'Access administrator').length,
    invited: userRows.filter((u) => u.status === 'Invited').length,
    withoutTwoStep: active.filter((u) => !u.twoStep).length,
  }
}

export async function fetchRoles(): Promise<RoleRow[]> {
  if (!canAccessSection(signedInUser, 'Users & Roles')) return []
  await refreshAllStores()
  return roleDefinitions.map((d) => ({
    name: d.name,
    description: d.permittedWork,
    users: userRows.filter((u) => u.role === d.name).length,
  }))
}

/** The columns the list can be sorted by, keyed as the table's sortKey */
const userSortValues: Record<string, ((u: UserRow) => SortValue) | undefined> = {
  name: (u) => u.name,
  role: (u) => u.role,
  lastSignIn: (u) => u.lastSignIn,
  twoStep: (u) => (u.twoStep ? 'On' : 'Off'),
  status: (u) => u.status,
}

export async function fetchUsers(query: UserQuery): Promise<Page<UserRow>> {
  if (!canAccessSection(signedInUser, 'Users & Roles')) return { rows: [], total: 0 }
  await refreshAllStores()
  const term = query.search.trim().toLowerCase()
  const matches = userRows.filter(
    (u) =>
      (query.role === 'all' || u.role === query.role) &&
      (query.status === 'all' || u.status === query.status) &&
      (!term || u.name.toLowerCase().includes(term) || u.id.toLowerCase().includes(term)),
  )
  const ordered = applySort(matches, query.sort, userSortValues)
  const pageSize = Math.max(1, Math.floor(query.pageSize) || 1)
  const page = Math.max(1, Math.floor(query.page) || 1)
  const start = (page - 1) * pageSize
  return { rows: ordered.slice(start, start + pageSize), total: matches.length }
}
