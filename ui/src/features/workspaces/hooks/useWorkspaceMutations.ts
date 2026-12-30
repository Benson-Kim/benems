import { wordsFor } from '@/lib/records/failures'
import type { CollaborationLink, LinkInput, Member, MemberInput, Motion, MotionInput, SchoolWindow, WindowChanges, WindowInput, Workspace, WorkspaceInput } from '../api/types'
import { workspacesApi } from '../api/workspacesApi'
import type { Choice } from '../model/words'
import { useWorkspacesWrite } from './useWorkspacesWrite'

const COMMITTEE = wordsFor('committee')
const SEAT = wordsFor('seat')
const MOTION = wordsFor('motion')
const LINK = wordsFor('shared record')
const VISIT = wordsFor('school visit')

type Saved<T> = (saved: T) => void

export function useCommitteeMutations() {
  const { form, add, change } = useWorkspacesWrite('Change a committee')
  return {
    form,
    create: (input: WorkspaceInput, onSaved: Saved<Workspace>) =>
      add({ intent: ['create', input], fallback: 'The committee could not be set up. Try again.', words: COMMITTEE, stepUp: true, onSaved }, (options) =>
        workspacesApi.createWorkspace(input, options),
      ),
    archive: (row: Workspace, reason: string, onSaved: Saved<Workspace>) =>
      change(row, { intent: ['archive', reason], fallback: 'The committee could not be closed. Try again.', words: COMMITTEE, stepUp: true, onSaved }, (options) =>
        workspacesApi.archiveWorkspace(row.id, reason, options),
      ),
  }
}

export function useMemberMutations(workspaceId: string) {
  const { form, add } = useWorkspacesWrite('Change who sits on a committee')
  return {
    form,
    appoint: (input: MemberInput, onSaved: Saved<Member>) =>
      add({ intent: [workspaceId, input], fallback: 'The person could not be appointed. Try again.', words: COMMITTEE, stepUp: true, onSaved }, (options) =>
        workspacesApi.appoint(workspaceId, input, options),
      ),
    remove: (row: Member, note: string, onSaved: Saved<Member>) =>
      add({ intent: [row.id, note], fallback: 'The person could not be removed. Try again.', words: SEAT, stepUp: true, onSaved }, (options) =>
        workspacesApi.removeMember(row, note, options),
      ),
  }
}

export function useMotionMutations(workspaceId: string) {
  const { form, add, change } = useWorkspacesWrite('Close a vote')
  return {
    form,
    create: (input: MotionInput, onSaved: Saved<Motion>) =>
      add({ intent: [workspaceId, input], fallback: 'The motion could not be put forward. Try again.', words: COMMITTEE, onSaved }, (options) =>
        workspacesApi.createMotion(workspaceId, input, options),
      ),
    vote: (row: Motion, choice: Choice, onSaved: Saved<Motion>) =>
      add({ intent: ['vote', row.id, choice], fallback: 'Your vote could not be recorded. Try again.', words: MOTION, onSaved }, (options) =>
        workspacesApi.vote(row, choice, options),
      ),
    close: (row: Motion, outcome: 'decide' | 'withdraw', onSaved: Saved<Motion>) =>
      change(row, { intent: [outcome], fallback: 'The vote could not be closed. Try again.', words: MOTION, stepUp: true, onSaved }, (options) =>
        workspacesApi.closeMotion(row, outcome, options),
      ),
    standAside: (row: Motion, reason: string, onSaved: () => void) =>
      add({ intent: ['aside', row.id, reason], fallback: 'This could not be recorded. Try again.', words: MOTION, onSaved }, (options) =>
        workspacesApi.standAside(row, reason, options),
      ),
  }
}

export type LinkStep = 'approve' | 'accept' | 'revoke'

export function useLinkMutations() {
  const { form, add, change } = useWorkspacesWrite('Decide what a committee shares')
  const send = { approve: workspacesApi.approveSource, accept: workspacesApi.acceptTarget }
  return {
    form,
    propose: (input: LinkInput, onSaved: Saved<CollaborationLink>) =>
      add({ intent: [input], fallback: 'The proposal could not be sent. Try again.', words: LINK, onSaved }, (options) => workspacesApi.proposeLink(input, options)),
    decide: (row: CollaborationLink, step: LinkStep, reason: string, onSaved: Saved<CollaborationLink>) =>
      change(row, { intent: [step, reason], fallback: 'This could not be saved. Try again.', words: LINK, stepUp: step !== 'revoke', onSaved }, (options) =>
        step === 'revoke' ? workspacesApi.revokeLink(row.id, reason, options) : send[step](row.id, options),
      ),
  }
}

export function useWindowMutations() {
  const { form, add, change } = useWorkspacesWrite('Plan a school visit')
  return {
    form,
    plan: (schoolId: string, input: WindowInput, onSaved: Saved<SchoolWindow>) =>
      add({ intent: [schoolId, input], fallback: 'The visit could not be planned. Try again.', words: VISIT, onSaved }, (options) =>
        workspacesApi.planWindow(schoolId, input, options),
      ),
    changeVisit: (row: Pick<SchoolWindow, 'id' | 'version'>, changes: WindowChanges, onSaved: Saved<SchoolWindow>) =>
      change(row, { intent: [changes], fallback: 'The visit could not be changed. Try again.', words: VISIT, onSaved }, (options) =>
        workspacesApi.changeWindow(row.id, changes, options),
      ),
  }
}
