import type { Page } from './beneficiaryList'
import { currentTermScores, progressRows, type EducationProgressRow } from './educationProgress'
import { mean } from './numbers'
import { schools, type School, type SchoolCategory } from './schoolDirectory'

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
}

export interface SchoolSummary {
  total: number
  counties: number
  enrolled: number
  averageScore: number | null
  reportCardsMissing: number
}

const enrolmentBySchool = new Map<string, EducationProgressRow[]>()
for (const row of progressRows) {
  enrolmentBySchool.set(row.beneficiary.school, [...(enrolmentBySchool.get(row.beneficiary.school) ?? []), row])
}

const enrolmentAt = (school: School) => enrolmentBySchool.get(school.name) ?? []

export const schoolRows: readonly SchoolRow[] = schools.map((school) => {
  const enrolled = enrolmentAt(school)
  const scores = currentTermScores(enrolled)
  return { ...school, enrolled: enrolled.length, averageScore: mean(scores), reportCardsReceived: scores.length }
})

export const schoolCounties = [...new Set(schools.map((s) => s.county))].sort()

export async function fetchSchoolSummary(): Promise<SchoolSummary> {
  const enrolled = schools.flatMap(enrolmentAt)
  const scores = currentTermScores(enrolled)
  return {
    total: schools.length,
    counties: schoolCounties.length,
    enrolled: enrolled.length,
    averageScore: mean(scores),
    reportCardsMissing: enrolled.length - scores.length,
  }
}

export async function fetchSchools(query: SchoolQuery): Promise<Page<SchoolRow>> {
  const term = query.search.trim().toLowerCase()
  const matches = schoolRows.filter(
    (s) =>
      (query.county === 'all' || s.county === query.county) &&
      (query.category === 'all' || s.category === query.category) &&
      (!term || s.name.toLowerCase().includes(term) || s.county.toLowerCase().includes(term)),
  )
  const start = (query.page - 1) * query.pageSize
  return { rows: matches.slice(start, start + query.pageSize), total: matches.length }
}
