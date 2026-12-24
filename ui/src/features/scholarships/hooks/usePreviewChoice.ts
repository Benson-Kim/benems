import { useMemo, useState } from 'react'
import { useInfiniteQuery } from '@tanstack/react-query'
import { isServerApiMode } from '@/lib/apiMode'
import { can } from '@/lib/permissions'
import { usePortalGraduateState } from '@/lib/portal'
import { useSignedInUser } from '@/lib/session'
import type { ApplicationItem } from '../api/types'
import { queryOf } from '../model/filters'
import { applicationsQuery } from './useScholarshipApplications'

const EVERYONE = queryOf(new URLSearchParams())
const NOBODY = { id: '', name: 'Nobody' }

/** Each graduate once, by name. */
export function graduatesOf(rows: readonly ApplicationItem[]) {
  const names = new Map(rows.map((row) => [row.graduate_id, row.graduate_name]))
  return [...names].map(([id, name]) => ({ id, name })).sort((a, b) => a.name.localeCompare(b.name) || a.id.localeCompare(b.id))
}

function useDemoChoice() {
  const { graduates, graduateId, setGraduateId, canPreview } = usePortalGraduateState()
  return { graduates, graduateId, setGraduateId, canPreview, cases: null }
}

function useServerChoice() {
  const user = useSignedInUser()
  // Applications open only to people who work across the organization, unlike the surveys and transcripts of one school
  const canPreview = can(user, 'portal.preview') && can(user, 'scholarship.view')
  const [chosenId, setChosenId] = useState('')
  const cases = useInfiniteQuery({ ...applicationsQuery(EVERYONE), enabled: canPreview })
  const graduates = useMemo(() => [NOBODY, ...graduatesOf(cases.data?.pages.flatMap((page) => page.items) ?? [])], [cases.data])
  return { graduates, graduateId: canPreview ? chosenId : '', setGraduateId: setChosenId, canPreview, cases }
}

/**
 * Whose page staff are looking at. The server has no list of graduates for this, so staff choose from
 * those whose applications are open to them, which are the only pages it would show them anyway.
 */
export const usePreviewChoice: () => ReturnType<typeof useDemoChoice> | ReturnType<typeof useServerChoice> = isServerApiMode ? useServerChoice : useDemoChoice
