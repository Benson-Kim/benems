export interface DocumentFilters {
  search: string
  category: string
  uploadedBy: string
  dateRange: string
  fromDate: string
  toDate: string
  tags: string
  expiryStatus: string
  fileType: string
}

export const defaultDocumentFilters: DocumentFilters = {
  search: '',
  category: 'All Categories',
  uploadedBy: 'All Users',
  dateRange: 'Any time',
  fromDate: '',
  toDate: '',
  tags: '',
  expiryStatus: 'All',
  fileType: 'All Types',
}

export function activeFilterCount(f: DocumentFilters) {
  let n = 0
  if (f.search.trim()) n++
  if (f.category !== defaultDocumentFilters.category) n++
  if (f.uploadedBy !== defaultDocumentFilters.uploadedBy) n++
  if (f.dateRange !== defaultDocumentFilters.dateRange) n++
  if (f.tags.trim()) n++
  if (f.expiryStatus !== defaultDocumentFilters.expiryStatus) n++
  if (f.fileType !== defaultDocumentFilters.fileType) n++
  return n
}
