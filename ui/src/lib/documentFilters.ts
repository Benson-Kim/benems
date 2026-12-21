export interface DocumentFilters {
  search: string
  category: string
  uploadedBy: string
  dateRange: string
  fromDate: string
  toDate: string
}

export const defaultDocumentFilters: DocumentFilters = {
  search: '',
  category: 'All Categories',
  uploadedBy: 'All Users',
  dateRange: 'Any time',
  fromDate: '',
  toDate: '',
}

export function activeFilterCount(f: DocumentFilters) {
  let n = 0
  if (f.search.trim()) n++
  if (f.category !== defaultDocumentFilters.category) n++
  if (f.uploadedBy !== defaultDocumentFilters.uploadedBy) n++
  if (f.dateRange !== defaultDocumentFilters.dateRange) n++
  return n
}
