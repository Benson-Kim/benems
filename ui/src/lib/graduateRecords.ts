export const enrolmentStates = ['Planned', 'Active', 'On Hold', 'Completed', 'Withdrawn'] as const
export type EnrolmentState = (typeof enrolmentStates)[number]

export interface Enrolment {
  course: string
  institution: string
  state: EnrolmentState
  lastUpdate: string | null
}

export interface GraduateDetails {
  kcseYear: number | null
  enrolments: Enrolment[]
  followUp: { reason: string; ownerId: string } | null
  editorId: string | null
  editedOn: string | null
}

export const noGraduateDetails: GraduateDetails = { kcseYear: null, enrolments: [], followUp: null, editorId: null, editedOn: null }

export interface GraduateSeed extends GraduateDetails {
  id: string
  name: string
  initials: string
  schoolId: string
  archived: boolean
  version: number
}

export const graduateSeeds: readonly GraduateSeed[] = [
  { id: 'KH-0412', name: 'Faith Njeri', initials: 'FN', schoolId: 'SCH-002', kcseYear: 2023, archived: false, enrolments: [{ course: 'BSc Nursing', institution: 'Moi University', state: 'Active', lastUpdate: '2025-03-14' }], followUp: null, editorId: 'VOL-002', editedOn: '2025-03-14', version: 3 },
  { id: 'KH-0388', name: 'Dennis Kiprono', initials: 'DK', schoolId: 'SCH-003', kcseYear: 2022, archived: false, enrolments: [{ course: 'BCom', institution: 'University of Nairobi', state: 'Active', lastUpdate: '2024-11-20' }], followUp: { reason: 'Semester results not received', ownerId: 'VOL-003' }, editorId: 'VOL-003', editedOn: '2024-11-20', version: 2 },
  { id: 'KH-0421', name: 'Winnie Akinyi', initials: 'WA', schoolId: 'SCH-004', kcseYear: 2024, archived: false, enrolments: [{ course: 'Diploma in Clinical Medicine', institution: 'KMTC Kisumu', state: 'Active', lastUpdate: '2025-04-02' }], followUp: { reason: 'Scholarship case needs the fee structure', ownerId: 'VOL-002' }, editorId: 'VOL-002', editedOn: '2025-04-02', version: 1 },
  { id: 'KH-0397', name: 'Ian Mwenda', initials: 'IM', schoolId: 'SCH-004', kcseYear: 2023, archived: false, enrolments: [{ course: 'BEd Arts', institution: 'Kenyatta University', state: 'Active', lastUpdate: null }], followUp: { reason: 'No academic update on record', ownerId: 'VOL-001' }, editorId: 'VOL-001', editedOn: '2025-02-11', version: 1 },
  { id: 'KH-0405', name: 'Cynthia Wairimu', initials: 'CW', schoolId: 'SCH-002', kcseYear: 2023, archived: false, enrolments: [{ course: 'BSc Computer Science', institution: 'JKUAT', state: 'Active', lastUpdate: '2025-02-18' }], followUp: null, editorId: 'VOL-009', editedOn: '2025-02-18', version: 2 },
  { id: 'KH-0379', name: 'Victor Omondi', initials: 'VO', schoolId: 'SCH-004', kcseYear: 2022, archived: false, enrolments: [{ course: 'Diploma in Electrical Engineering', institution: 'Kisumu National Polytechnic', state: 'On Hold', lastUpdate: '2024-09-05' }], followUp: { reason: 'Course on hold over unpaid fees', ownerId: 'VOL-002' }, editorId: 'VOL-002', editedOn: '2024-09-05', version: 2 },
  { id: 'KH-0430', name: 'Purity Chelangat', initials: 'PC', schoolId: 'SCH-003', kcseYear: 2024, archived: false, enrolments: [], followUp: null, editorId: 'VOL-003', editedOn: '2025-01-15', version: 1 },
  { id: 'KH-0391', name: 'Moses Barasa', initials: 'MB', schoolId: 'SCH-001', kcseYear: 2023, archived: false, enrolments: [{ course: 'LLB', institution: 'Moi University', state: 'Active', lastUpdate: '2025-01-30' }], followUp: null, editorId: 'VOL-009', editedOn: '2025-01-30', version: 1 },
  { id: 'KH-0350', name: 'Lilian Moraa', initials: 'LM', schoolId: 'SCH-002', kcseYear: 2021, archived: false, enrolments: [{ course: 'BSc Nursing', institution: 'Kenyatta University', state: 'On Hold', lastUpdate: '2025-03-01' }], followUp: null, editorId: 'VOL-002', editedOn: '2025-03-01', version: 4 },
  { id: 'KH-0362', name: 'Edwin Kipchumba', initials: 'EK', schoolId: 'SCH-003', kcseYear: 2021, archived: false, enrolments: [{ course: 'BEd Science', institution: 'Maseno University', state: 'Active', lastUpdate: '2024-06-10' }], followUp: null, editorId: 'VOL-003', editedOn: '2024-06-10', version: 2 },
  { id: 'KH-0344', name: 'Janet Nduta', initials: 'JN', schoolId: 'SCH-002', kcseYear: 2020, archived: false, enrolments: [{ course: 'Diploma in Nursing', institution: 'KMTC Nairobi', state: 'Completed', lastUpdate: '2024-12-13' }], followUp: null, editorId: 'VOL-009', editedOn: '2024-12-13', version: 3 },
  { id: 'KH-0371', name: 'Hassan Abdi', initials: 'HA', schoolId: 'SCH-003', kcseYear: 2023, archived: false, enrolments: [{ course: 'BSc Actuarial Science', institution: 'Strathmore University', state: 'Active', lastUpdate: '2025-04-10' }, { course: 'CPA Section 1', institution: 'KASNEB', state: 'On Hold', lastUpdate: null }], followUp: null, editorId: 'VOL-001', editedOn: '2025-04-10', version: 2 },
  { id: 'KH-0298', name: 'Brian Wekesa', initials: 'BW', schoolId: 'SCH-001', kcseYear: 2019, archived: true, enrolments: [{ course: 'BTech Civil Engineering', institution: 'Technical University of Kenya', state: 'Completed', lastUpdate: '2023-11-30' }], followUp: null, editorId: 'VOL-009', editedOn: '2024-02-05', version: 5 },
]
