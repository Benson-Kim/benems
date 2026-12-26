import { useMemo, useState } from 'react'
import { useInfiniteQuery, useQuery, useQueryClient } from '@tanstack/react-query'
import { scholarshipKeys } from '../api/keys'
import { rubricsApi, type AmendmentInput, type AmendmentItem, type ContestAnswer, type ContestItem, type RubricItem, type RubricPreview } from '../api/rubricsApi'
import type { ScholarshipCycle } from '../api/types'
import { CONTEST_WORDS, CYCLE_WORDS, RULES_WORDS } from '../model/errors'
import type { Rules } from '../model/rubricTypes'
import { useWrite, type Write } from './useWrite'

export const useCycleRubrics = (cycleId: string) =>
  useQuery({ queryKey: scholarshipKeys.rubrics(cycleId), queryFn: ({ signal }) => rubricsApi.listRubrics(cycleId, signal) })

export const useCycleAmendments = (cycleId: string) =>
  useQuery({ queryKey: scholarshipKeys.amendments(cycleId), queryFn: ({ signal }) => rubricsApi.listAmendments(cycleId, signal) })

/** Rules decide who is eligible everywhere, so every scholarship figure is read again after a change to them. */
export function useRulesWrite(cycle: ScholarshipCycle) {
  const client = useQueryClient()
  const { save, ...form } = useWrite('change scholarship rules')
  const reload = () => client.invalidateQueries({ queryKey: scholarshipKeys.all })
  const change = <T>(write: Pick<Write<T>, 'intent' | 'send' | 'fallback' | 'stepUp' | 'words'>, onSaved: (saved: T) => void) =>
    save({ words: RULES_WORDS, ...write, settle: reload, onStale: () => void reload() }, onSaved)

  return {
    ...form,
    saveDraft: (draft: { version: number } | null, rules: Rules, reference: string, onSaved: () => void) => {
      const input = { ...rules, ...(reference ? { dpia_reference_code: reference } : {}) }
      change(
        {
          intent: ['draft', cycle.id, draft?.version, input],
          send: (key) =>
            draft ? rubricsApi.saveDraft(cycle.id, input, { key, version: draft.version }) : rubricsApi.createDraft(cycle.id, input, { key }),
          fallback: 'The rules could not be saved. Try again.',
        },
        onSaved,
      )
    },
    open: (rubric: RubricItem, onSaved: () => void) =>
      change(
        {
          intent: ['open', cycle.id, cycle.version, rubric.id, rubric.version],
          send: (key) => rubricsApi.open(cycle.id, { rubric_id: rubric.id, rubric_version: rubric.version }, { key, version: cycle.version }),
          fallback: 'The cycle could not be opened. Try again.',
          stepUp: true,
          words: CYCLE_WORDS,
        },
        onSaved,
      ),
    propose: (input: AmendmentInput, onSaved: () => void) =>
      change(
        {
          intent: ['propose', cycle.id, cycle.version, input],
          send: (key) => rubricsApi.propose(cycle.id, input, { key, version: cycle.version }),
          fallback: 'The change could not be proposed. Try again.',
          stepUp: true,
          words: CYCLE_WORDS,
        },
        onSaved,
      ),
    approve: (amendment: AmendmentItem, onSaved: () => void) =>
      change(
        {
          intent: ['approve', amendment.id, amendment.version],
          send: (key) => rubricsApi.approve(cycle.id, amendment.id, { key, version: amendment.version }),
          fallback: 'The change could not be approved. Try again.',
          stepUp: true,
        },
        onSaved,
      ),
  }
}

/** What rules would do to a group of people. Nothing is stored, and the answer belongs only to the rules it was asked for. */
export function useRulesPreview(cycleId: string) {
  const { save, ...form } = useWrite('try scholarship rules')
  const [preview, setPreview] = useState<RubricPreview | null>(null)
  return {
    ...form,
    preview,
    run: (rules: Rules) =>
      save(
        {
          intent: ['preview', cycleId, rules],
          send: () => rubricsApi.preview(cycleId, rules),
          settle: async () => undefined,
          onStale: () => undefined,
          fallback: 'The rules could not be tried. Try again.',
          words: RULES_WORDS,
        },
        setPreview,
      ),
  }
}

export function useShortlist(cycleId: string) {
  const list = useInfiniteQuery({
    queryKey: scholarshipKeys.shortlist(cycleId),
    queryFn: ({ pageParam, signal }) => rubricsApi.shortlist(cycleId, pageParam, signal),
    initialPageParam: 0,
    getNextPageParam: (page) => page.next_offset,
    enabled: cycleId !== '',
  })
  return { list, rows: useMemo(() => list.data?.pages.flatMap((page) => page.items) ?? [], [list.data]), first: list.data?.pages[0] }
}

export function useContests() {
  const list = useInfiniteQuery({
    queryKey: scholarshipKeys.contests,
    queryFn: ({ pageParam, signal }) => rubricsApi.listContests(pageParam, signal),
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.next_cursor,
  })
  return { list, rows: useMemo(() => list.data?.pages.flatMap((page) => page.items) ?? [], [list.data]) }
}

export function useContestAnswer(contest: ContestItem) {
  const client = useQueryClient()
  const { save, ...form } = useWrite('answer a request')
  const reload = () => client.invalidateQueries({ queryKey: scholarshipKeys.all })
  return {
    ...form,
    answer: (input: ContestAnswer, onSaved: () => void) =>
      save(
        {
          intent: ['answer', contest.id, contest.version, input],
          send: (key) => rubricsApi.answerContest(contest.id, input, { key, version: contest.version }),
          settle: reload,
          onStale: () => void reload(),
          fallback: 'The answer could not be saved. Try again.',
          words: CONTEST_WORDS,
        },
        onSaved,
      ),
  }
}
