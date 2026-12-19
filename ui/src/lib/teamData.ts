import type { DutyAssignment, Task } from './missionTypes'

export const dutyAssignments: readonly DutyAssignment[] = [
  { id: 'DA-01', memberId: 'TM-01', duty: 'LEADERSHIP', scope: { kind: 'ORGANIZATION' }, from: '2025-01-01', until: null, handoverToId: null },
  { id: 'DA-02', memberId: 'TM-04', duty: 'LEADERSHIP', scope: { kind: 'EVENT', eventId: 'MT-2027' }, from: '2026-09-01', until: '2027-08-31', handoverToId: null },
  { id: 'DA-03', memberId: 'TM-05', duty: 'RETREAT_FACILITATOR', scope: { kind: 'EVENT', eventId: 'MT-2027' }, from: '2026-10-01', until: '2027-07-21', handoverToId: null },
  { id: 'DA-04', memberId: 'TM-06', duty: 'RETREAT_FACILITATOR', scope: { kind: 'EVENT', eventId: 'MT-2027' }, from: null, until: null, handoverToId: null },
  { id: 'DA-05', memberId: 'TM-09', duty: 'TRANSPORT', scope: { kind: 'EVENT', eventId: 'MT-2027' }, from: '2026-10-15', until: '2027-07-31', handoverToId: null },
  { id: 'DA-06', memberId: 'TM-07', duty: 'SCHOOL_COMMUNICATION', scope: { kind: 'SCHOOL', schoolName: 'Kaaga Girls' }, from: '2026-01-01', until: null, handoverToId: null },
  { id: 'DA-07', memberId: 'TM-08', duty: 'ENGAGEMENT', scope: { kind: 'ORGANIZATION' }, from: '2026-04-01', until: null, handoverToId: null },
  { id: 'DA-08', memberId: 'TM-11', duty: 'PSS', scope: { kind: 'ORGANIZATION' }, from: '2024-05-01', until: '2026-03-31', handoverToId: 'TM-10' },
  { id: 'DA-09', memberId: 'TM-10', duty: 'PSS', scope: { kind: 'ORGANIZATION' }, from: '2026-04-01', until: null, handoverToId: null },
  { id: 'DA-10', memberId: 'TM-02', duty: 'WEBSITE', scope: { kind: 'ORGANIZATION' }, from: '2026-02-01', until: null, handoverToId: null },
]

export const tasks: readonly Task[] = [
  { id: 'TK-01', title: 'Confirm retreat hall booking', description: 'Get the three-day hall confirmation in writing.', ownerId: 'TM-04', collaboratorIds: [], eventId: 'MT-2027', graduateId: null, due: '2026-10-31', completedAt: '2026-10-28T09:00:00Z', requiredForEvent: true, state: 'DONE' },
  { id: 'TK-02', title: 'Agree school visit dates', description: 'Ask each partner school for two possible visit days.', ownerId: 'TM-07', collaboratorIds: ['TM-04'], eventId: 'MT-2027', graduateId: null, due: '2026-11-01', completedAt: null, requiredForEvent: true, state: 'IN_PROGRESS' },
  { id: 'TK-03', title: 'Order retreat workbooks', description: 'Waiting on the final session list before printing.', ownerId: 'TM-05', collaboratorIds: ['TM-06'], eventId: 'MT-2027', graduateId: null, due: '2026-12-15', completedAt: null, requiredForEvent: true, state: 'BLOCKED' },
  { id: 'TK-04', title: 'Second bus quote', description: 'Compare at least two transport quotes.', ownerId: 'TM-09', collaboratorIds: [], eventId: 'MT-2027', graduateId: null, due: '2026-11-20', completedAt: null, requiredForEvent: false, state: 'TODO' },
  { id: 'TK-05', title: 'Draft GND invitation', description: 'Short invitation text for graduates; date still to be set.', ownerId: 'TM-08', collaboratorIds: [], eventId: 'MT-2027', graduateId: null, due: null, completedAt: null, requiredForEvent: false, state: 'TODO' },
  { id: 'TK-06', title: 'Harambee venue shortlist', description: 'Three venue options with capacity and rough cost.', ownerId: 'TM-10', collaboratorIds: [], eventId: 'EV-HAR-2027', graduateId: null, due: '2026-10-15', completedAt: null, requiredForEvent: false, state: 'TODO' },
  { id: 'TK-07', title: 'Update the volunteer page', description: 'Replace last year’s photos and dates on the website.', ownerId: 'TM-02', collaboratorIds: [], eventId: null, graduateId: null, due: null, completedAt: null, requiredForEvent: false, state: 'IN_PROGRESS' },
  { id: 'TK-08', title: 'Mentoring follow-up call', description: 'One follow-up call about course registration.', ownerId: 'TM-10', collaboratorIds: [], eventId: null, graduateId: 'KH-0322', due: '2026-11-30', completedAt: null, requiredForEvent: false, state: 'TODO' },
  { id: 'TK-09', title: 'PSS term check-in plan', description: 'Plan handed over with the PSS duty.', ownerId: 'TM-11', collaboratorIds: [], eventId: null, graduateId: null, due: '2026-03-15', completedAt: '2026-03-10T14:00:00Z', requiredForEvent: false, state: 'DONE' },
  { id: 'TK-10', title: 'Charity date poster', description: 'Dropped once the charity moved to the 27th.', ownerId: 'TM-08', collaboratorIds: [], eventId: 'EV-CHR-27', graduateId: null, due: '2026-09-30', completedAt: null, requiredForEvent: false, state: 'CANCELLED' },
]
