import { useTeamMembers } from './useTeamMembers'

/** Members who hold a volunteer role. */
export const useVolunteers = () => useTeamMembers({ volunteersOnly: true })
