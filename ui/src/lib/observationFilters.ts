export interface ObservationFilters {
  search: string
  type: string
  status: string
  recordedBy: string
  fromDate: string
  toDate: string
}

export const defaultObservationFilters: ObservationFilters = {
  search: '',
  type: 'All Types',
  status: 'All Statuses',
  recordedBy: 'All Users',
  fromDate: '',
  toDate: '',
}

export function activeObservationFilterCount(f: ObservationFilters) {
  let n = 0
  if (f.search.trim()) n++
  if (f.type !== defaultObservationFilters.type) n++
  if (f.status !== defaultObservationFilters.status) n++
  if (f.recordedBy !== defaultObservationFilters.recordedBy) n++
  if (f.fromDate || f.toDate) n++
  return n
}
