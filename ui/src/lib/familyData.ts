import { Home, BookOpen, User, CalendarDays } from 'lucide-react'
import type { BeneficiaryStage } from './beneficiaryList'
import type { FamilyMember, FamilyOverview, FamilyNoteEntry, FamilyDocumentEntry } from './familyTypes'

export const beneficiary = {
  name: 'John Kamau',
  initials: 'JK',
  status: 'Active' as const,
  typeBadge: 'Secondary student' satisfies BeneficiaryStage,
  id: 'BEN-2025-000123',
  info: [
    { icon: Home, label: 'School', value: 'Muthara Mixed Day (MMDSS)' },
    { icon: BookOpen, label: 'Form', value: 'Form 2' },
    { icon: User, label: 'Guardian', value: 'Peter Kamau (Father)' },
    { icon: CalendarDays, label: 'Last School Visit', value: '18 Apr 2025' },
  ],
}

export const familyOverview: FamilyOverview = {
  familyStatus: 'Two Parent Family',
  householdSize: '5 members',
  residence: 'Ruiru, Kiambu County',
  socioeconomicStatus: 'Low Income',
  primaryLanguage: 'Kikuyu',
  housingType: 'Rental',
  accessToBasicServices: 'Yes',
  distanceToSchool: '5.2 km',
}

export const familyMembers: FamilyMember[] = [
  {
    id: 'fm-1',
    name: 'Peter Kamau',
    initials: 'PK',
    relationship: 'Father',
    occupation: 'Driver',
    phone: '+254 712 345 678',
    avatarColor: 'bg-blue-100 text-blue-700',
    dob: '04 Mar 1978',
    age: 48,
    gender: 'Male',
    maritalStatus: 'Married',
    employmentStatus: 'Employed',
    educationLevel: 'Secondary',
    monthlyIncome: 'KSh 15,000 - 30,000',
    addedBy: 'Grace Wanjiku',
    dateAdded: '10 Jan 2024',
  },
  {
    id: 'fm-2',
    name: 'Nancy Kamau',
    initials: 'NM',
    relationship: 'Mother',
    occupation: 'Tailor',
    phone: '+254 722 456 789',
    avatarColor: 'bg-pink-100 text-pink-700',
    dob: '12 Mar 1980',
    age: 45,
    gender: 'Female',
    maritalStatus: 'Married',
    employmentStatus: 'Self Employed',
    educationLevel: 'Secondary',
    monthlyIncome: 'KSh 15,000 - 30,000',
    email: 'nancy.kamau@example.com',
    idNumber: '12345678',
    addedBy: 'Grace Wanjiku',
    dateAdded: '15 Apr 2025',
  },
  {
    id: 'fm-3',
    name: 'Alice Kamau',
    initials: 'AK',
    relationship: 'Sister',
    age: 14,
    grade: 'Form 1',
    school: 'Muthara Mixed Day (MMDSS)',
    avatarColor: 'bg-amber-100 text-amber-700',
  },
  {
    id: 'fm-4',
    name: 'Brian Kamau',
    initials: 'BK',
    relationship: 'Brother',
    age: 8,
    grade: 'Grade 3',
    school: 'Muthara Mixed Day (MMDSS)',
    avatarColor: 'bg-emerald-100 text-emerald-700',
  },
]

export const familyNotes: FamilyNoteEntry[] = [
  {
    id: 'fn-1',
    text: "Family is supportive of John's education and actively involved in his progress.",
    author: 'Grace Wanjiku',
    timestamp: '2 May 2025, 10:30 AM',
  },
]

export const familyDocuments: FamilyDocumentEntry[] = [
  { id: 'fd-1', name: 'Parent ID - Father', uploadedDate: '10 Jan 2024' },
  { id: 'fd-2', name: 'Parent ID - Mother', uploadedDate: '10 Jan 2024' },
  { id: 'fd-3', name: 'Utility Bill', uploadedDate: '05 Oct 2023' },
  { id: 'fd-4', name: 'Family Photo', uploadedDate: '05 Oct 2023' },
]

export const currentPrimaryContact = 'Peter Kamau (Father)'
