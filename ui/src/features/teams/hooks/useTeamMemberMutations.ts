import { useQueryClient } from '@tanstack/react-query'
import { teamsApi } from '../api/teamsApi'
import type { MemberInput, TeamMember } from '../api/types'
import { LINK_WORDS, MEMBER_WORDS } from '../model/errors'
import type { FailureWords } from '@/lib/records/failures'
import { keepSaved, refreshAround, reload } from './refresh'
import { useTeamsKeys } from './useTeamsKeys'
import { useWrite } from './useWrite'

type Ref = Pick<TeamMember, 'id' | 'version'>
type Done<T> = (saved: T) => void

/** Changes to one team member. Each form or dialog uses its own. */
export function useTeamMemberMutations() {
  const client = useQueryClient()
  const keys = useTeamsKeys()
  const { save, ...form } = useWrite('change this team member')

  const change = (
    { id, version }: Ref,
    intent: readonly unknown[],
    send: (options: { key: string; version: number }) => Promise<TeamMember>,
    fallback: string,
    onSaved?: Done<TeamMember>,
    { stepUp = false, words = MEMBER_WORDS }: { stepUp?: boolean; words?: FailureWords } = {},
  ) =>
    save(
      {
        intent: [id, version, ...intent],
        send: (key) => send({ key, version }),
        settle: (saved) => keepSaved(client, keys, keys.member(id), saved),
        onStale: () => reload(client, keys, keys.member(id)),
        fallback,
        words,
        stepUp,
      },
      onSaved,
    )

  return {
    form,
    create: (input: MemberInput, onSaved?: Done<TeamMember>) =>
      save(
        {
          intent: ['create', input],
          send: (key) => teamsApi.createMember(input, { key }),
          settle: (saved) => keepSaved(client, keys, keys.member(saved.id), saved),
          onStale: () => refreshAround(client, keys),
          fallback: 'The team member could not be added. Try again.',
          words: MEMBER_WORDS,
        },
        onSaved,
      ),
    update: (ref: Ref, changes: Partial<MemberInput>, onSaved?: Done<TeamMember>) =>
      change(ref, ['update', changes], (options) => teamsApi.updateMember(ref.id, changes, options), 'The team member could not be saved. Try again.', onSaved),
    archive: (ref: Ref, reason: string, onSaved?: Done<TeamMember>) =>
      change(ref, ['archive', reason], (options) => teamsApi.archiveMember(ref.id, reason, options), 'The team member could not be archived. Try again.', onSaved),
    restore: (ref: Ref, onSaved?: Done<TeamMember>) =>
      change(ref, ['restore'], (options) => teamsApi.restoreMember(ref.id, options), 'The team member could not be restored. Try again.', onSaved),
    linkAccount: (ref: Ref, userId: string, onSaved?: Done<TeamMember>) =>
      change(ref, ['link', userId], (options) => teamsApi.linkAccount(ref.id, userId, options), 'The account could not be linked. Try again.', onSaved, { stepUp: true, words: LINK_WORDS }),
    unlinkAccount: (ref: Ref, onSaved?: Done<TeamMember>) =>
      change(ref, ['unlink'], (options) => teamsApi.unlinkAccount(ref.id, options), 'The account could not be unlinked. Try again.', onSaved, { stepUp: true }),
    remove: ({ id, version }: Ref, onSaved?: () => void) =>
      save(
        {
          intent: [id, version, 'delete'],
          send: (key) => teamsApi.deleteMember(id, { key, version }),
          settle: async () => {
            await client.cancelQueries({ queryKey: keys.all })
            client.removeQueries({ queryKey: keys.member(id) })
            refreshAround(client, keys)
          },
          onStale: () => reload(client, keys, keys.member(id)),
          fallback: 'The team member could not be deleted. Try again.',
          words: MEMBER_WORDS,
          stepUp: true,
        },
        onSaved,
      ),
  }
}
