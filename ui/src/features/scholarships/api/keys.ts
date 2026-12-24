import type { ApplicationQuery } from './types'

export const scholarshipKeys = {
  all: ['scholarships'] as const,
  summary: ['scholarships', 'summary'] as const,
  cycles: ['scholarships', 'cycles'] as const,
  applications: ['scholarships', 'applications'] as const,
  applicationList: (query: ApplicationQuery) => ['scholarships', 'applications', query] as const,
  /** Everything loaded for one case: its detail, assignments, decisions and award. */
  case: (id: string) => ['scholarships', 'case', id] as const,
  detail: (id: string) => ['scholarships', 'case', id, 'detail'] as const,
  assignments: (id: string) => ['scholarships', 'case', id, 'assignments'] as const,
  decisions: (id: string) => ['scholarships', 'case', id, 'decisions'] as const,
  award: (applicationId: string, awardId: string) => ['scholarships', 'case', applicationId, 'award', awardId] as const,
  portal: ['scholarships', 'portal'] as const,
  mine: (graduateId: string) => ['scholarships', 'portal', 'mine', graduateId] as const,
  awardHistory: (id: string) => ['scholarships', 'portal', 'award-history', id] as const,
}
