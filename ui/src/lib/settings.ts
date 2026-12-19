import { formatDate } from './dates'

export interface Setting {
  label: string
  value: string
}

export interface SettingsSection {
  id: string
  title: string
  description: string
  settings: Setting[]
  changedOn: string
  changedBy: string
}

const term = (label: string, start: string, end: string): Setting => ({
  label,
  value: `${formatDate(start)} to ${formatDate(end)}`,
})

const sections: readonly SettingsSection[] = [
  {
    id: 'organisation',
    title: 'Organisation',
    description: 'How KenyaHELP appears on reports and exports.',
    settings: [
      { label: 'Organisation name', value: 'KenyaHELP' },
      { label: 'Country', value: 'Kenya' },
      { label: 'Time zone', value: 'Africa/Nairobi (EAT, UTC+3)' },
      { label: 'Date format', value: `Day, month, year (${formatDate('2025-01-06')})` },
      { label: 'Currency', value: 'Kenyan shilling (KES)' },
    ],
    changedOn: '2025-01-10',
    changedBy: 'Faith Njeri',
  },
  {
    id: 'academic-calendar',
    title: 'Academic calendar',
    description: 'Terms used for report cards and education progress.',
    settings: [
      { label: 'Academic year', value: '2025' },
      term('Term 1', '2025-01-06', '2025-04-04'),
      term('Term 2', '2025-04-28', '2025-08-01'),
      term('Term 3', '2025-08-25', '2025-10-31'),
      { label: 'Report cards due', value: '14 days after each term ends' },
    ],
    changedOn: '2025-01-03',
    changedBy: 'John Mutua',
  },
  {
    id: 'security',
    title: 'Sign-in and security',
    description: 'Rules every account follows when signing in.',
    settings: [
      { label: 'Two-step sign-in', value: 'Required for Administrators and Programme Managers' },
      { label: 'Session timeout', value: 'After 30 minutes of inactivity' },
      { label: 'Minimum password length', value: '12 characters' },
      { label: 'Failed sign-in lockout', value: '15 minutes after 5 failed attempts' },
      { label: 'Invitation links expire', value: 'After 7 days' },
    ],
    changedOn: '2025-02-14',
    changedBy: 'Faith Njeri',
  },
  {
    id: 'notifications',
    title: 'Notifications',
    description: 'Emails BeneMS sends, and who receives them.',
    settings: [
      { label: 'Weekly summary', value: 'Mondays, to Programme Managers' },
      { label: 'Follow-up reminders', value: 'To the case owner, when a beneficiary needs follow-up' },
      { label: 'Report card reminders', value: 'To case workers, 7 days before report cards are due' },
    ],
    changedOn: '2025-03-05',
    changedBy: 'John Mutua',
  },
  {
    id: 'documents-data',
    title: 'Documents and data',
    description: 'Uploads, exports and how long records are kept.',
    settings: [
      { label: 'Accepted uploads', value: 'PDF, JPG, PNG' },
      { label: 'Maximum file size', value: '10 MB' },
      { label: 'Who can export', value: 'Programme Managers and Administrators' },
      { label: 'Record retention', value: '7 years after a beneficiary leaves the programme' },
    ],
    changedOn: '2025-01-10',
    changedBy: 'Faith Njeri',
  },
]

export async function fetchSettings(): Promise<SettingsSection[]> {
  return [...sections]
}
