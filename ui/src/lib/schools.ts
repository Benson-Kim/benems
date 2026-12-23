import { refreshAllStores } from './mockStore'
import type { Page } from './beneficiaryList'
import { currentTermScores, getProgressRows, type EducationProgressRow } from './educationProgress'
import { mean } from './numbers'
import { canAccessSection } from './permissions'
import { schools, type School, type SchoolCategory } from './schoolDirectory'
import { signedInUser } from './session'
import { applySort, type SortState, type SortValue } from './sort'

export { schoolCategories, type SchoolCategory } from './schoolDirectory'

export interface SchoolRow extends School {
  enrolled: number
  averageScore: number | null
  reportCardsReceived: number
}

export interface SchoolQuery {
  search: string
  county: string
  category: SchoolCategory | 'all'
  page: number
  pageSize: number
  /** the whole list is ordered before it is paged */
  sort?: SortState | null
}

export interface SchoolSummary {
  total: number
  counties: number
  enrolled: number
  averageScore: number | null
  reportCardsMissing: number
}

function enrolmentMap(): Map<string, EducationProgressRow[]> {
  const map = new Map<string, EducationProgressRow[]>()
  for (const row of getProgressRows(['Schools', 'Education', 'Reports'])) {
    map.set(row.beneficiary.school, [...(map.get(row.beneficiary.school) ?? []), row])
  }
  return map
}

function canReadSchools(): boolean {
  return (
    canAccessSection(signedInUser, 'Schools') ||
    canAccessSection(signedInUser, 'Education') ||
    canAccessSection(signedInUser, 'Reports')
  )
}

export function isSchoolInScope(schoolName: string): boolean {
  if (!canReadSchools()) return false
  if (signedInUser.role === 'System Admin') return true
  if (signedInUser.scope.some((s) => s.kind === 'ORGANIZATION')) return true
  const target = schoolName.trim()
  return signedInUser.scope.some((s) => s.kind === 'SCHOOL' && s.schoolName.trim() === target)
}

export function getSchoolRows(): SchoolRow[] {
  if (!canReadSchools()) return []
  const bySchool = enrolmentMap()
  return schools
    .filter((school) => isSchoolInScope(school.name))
    .map((school) => {
      const enrolled = bySchool.get(school.name) ?? []
      const scores = currentTermScores(enrolled)
      return { ...school, enrolled: enrolled.length, averageScore: mean(scores), reportCardsReceived: scores.length }
    })
}

export const schoolCounties = [...new Set(schools.map((s) => s.county))].sort()

export async function fetchSchoolSummary(): Promise<SchoolSummary> {
  await refreshAllStores()
  const visible = schools.filter((s) => isSchoolInScope(s.name))
  const bySchool = enrolmentMap()
  const enrolled = visible.flatMap((s) => bySchool.get(s.name) ?? [])
  const scores = currentTermScores(enrolled)
  const counties = new Set(visible.map((s) => s.county)).size
  return {
    total: visible.length,
    counties,
    enrolled: enrolled.length,
    averageScore: mean(scores),
    reportCardsMissing: enrolled.length - scores.length,
  }
}

/** The columns the list can be sorted by, keyed as the table's sortKey */
const schoolSortValues: Record<string, ((s: SchoolRow) => SortValue) | undefined> = {
  name: (s) => s.name,
  category: (s) => s.category,
  enrolled: (s) => s.enrolled,
  averageScore: (s) => s.averageScore,
}

export async function fetchSchools(query: SchoolQuery): Promise<Page<SchoolRow>> {
  await refreshAllStores()
  const term = query.search.trim().toLowerCase()
  const matches = getSchoolRows().filter(
    (s) =>
      (query.county === 'all' || s.county === query.county) &&
      (query.category === 'all' || s.category === query.category) &&
      (!term || s.name.toLowerCase().includes(term) || s.county.toLowerCase().includes(term)),
  )
  const ordered = applySort(matches, query.sort, schoolSortValues)
  const pageSize = Math.max(1, Math.floor(query.pageSize) || 1)
  const page = Math.max(1, Math.floor(query.page) || 1)
  const start = (page - 1) * pageSize
  return { rows: ordered.slice(start, start + pageSize), total: matches.length }
}
