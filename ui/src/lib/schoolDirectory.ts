export const schoolCategories = ['National', 'Extra-County', 'County', 'Sub-County'] as const
export type SchoolCategory = (typeof schoolCategories)[number]

export interface School {
  id: string
  name: string
  county: string
  category: SchoolCategory
  type: string
}

export const schools: readonly School[] = [
  { id: 'SCH-001', name: 'Kaaga Boys', county: 'Meru', category: 'Extra-County', type: 'Boys, Boarding' },
  { id: 'SCH-002', name: 'Kaaga Girls', county: 'Meru', category: 'Extra-County', type: 'Girls, Boarding' },
  { id: 'SCH-003', name: 'Bishop Lawi Imathiu Secondary School', county: 'Meru', category: 'County', type: 'Mixed, Boarding' },
  { id: 'SCH-004', name: 'Muthara Mixed Day (MMDSS)', county: 'Meru', category: 'Sub-County', type: 'Mixed, Day' },
]

export const schoolNames = schools.map((school) => school.name)
