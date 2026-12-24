import type { QueryKey } from '@tanstack/react-query'

/** Everything on screen that a change to a beneficiary can make out of date. */
export const beneficiaryQueryKeys: readonly QueryKey[] = [
  ['beneficiary'],
  ['beneficiaries'],
  ['beneficiary-search'],
  ['portal-graduates'],
  ['own-graduate'],
  ['graduates'],
  ['graduate-summary'],
  ['engagements'],
  ['engagement-summary'],
  ['volunteers'],
  ['volunteer-summary'],
  ['reports'],
  ['report-summary'],
  ['schools'],
  ['school-summary'],
  ['education-progress'],
  ['education-summary'],
  ['academic-progress'],
  ['progress-summary'],
  ['scholarship-applications'],
  ['scholarship-summary'],
  ['my-scholarships'],
  ['dashboard-summary'],
]
