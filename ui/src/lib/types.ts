export interface Doc {
  id: string
  name: string
  category: string
  uploadedBy: string
  date: string
  size: string
}

export const documentCategories = ['Admission', 'Identity', 'Academic', 'Health', 'Other'] as const
export type DocumentCategory = (typeof documentCategories)[number]
