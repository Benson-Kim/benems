export interface FamilyMember {
  id: string
  name: string
  initials: string
  relationship: string
  occupation?: string
  phone?: string
  age?: number
  grade?: string
  school?: string
  dob?: string
  gender?: string
  maritalStatus?: string
  employmentStatus?: string
  email?: string
  educationLevel?: string
  monthlyIncome?: string
  idNumber?: string
  notes?: string
  addedBy?: string
  dateAdded?: string
  avatarColor?: string
  status?: 'Active' | 'Inactive'
  deactivationReason?: string
  deactivationNotes?: string
}

export interface FamilyOverview {
  familyStatus: string
  householdSize: string
  residence: string
  socioeconomicStatus: string
  primaryLanguage: string
  housingType: string
  accessToBasicServices: string
  distanceToSchool: string
}

export interface FamilyNoteEntry {
  id: string
  text: string
  author: string
  timestamp: string
  visibility?: string
  date?: string
  attachmentName?: string
  reminderDate?: string
  reminderTo?: string
}

export interface FamilyDocumentEntry {
  id: string
  name: string
  uploadedDate: string
  category?: string
  relatedMember?: string
  size?: string
}
