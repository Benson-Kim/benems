/**
 * Cache keys for one sign-in. The session is part of every key, so an answer that arrives after a change of person
 * is never shown to the next one.
 */
export function surveysKeys(session: number) {
  const all = ['surveys-api', session] as const
  const staff = [...all, 'staff'] as const
  const own = [...all, 'own'] as const
  return {
    all,
    staff,
    bank: (query: object) => [...staff, 'bank', query] as const,
    bankVersions: (id: string) => [...staff, 'bank-versions', id] as const,
    figures: [...staff, 'figures'] as const,
    instruments: [...staff, 'instruments'] as const,
    instrument: (id: string) => [...staff, 'instrument', id] as const,
    /** A draft is written over in place, so the record's version tells one text of it from the next. */
    version: (id: string, version: number) => [...staff, 'version', id, version] as const,
    campaigns: (status: string) => [...staff, 'campaigns', status] as const,
    campaign: (id: string) => [...staff, 'campaign', id] as const,
    audience: (id: string) => [...staff, 'audience', id] as const,
    results: (id: string) => [...staff, 'results', id] as const,
    answerSets: (id: string) => [...staff, 'answer-sets', id] as const,
    answerSet: (id: string) => [...staff, 'answer-set', id] as const,
    remarks: (id: string) => [...staff, 'remarks', id] as const,
    places: [...all, 'places'] as const,
    ownList: [...own, 'list'] as const,
    ownSurvey: (id: string) => [...own, 'survey', id] as const,
    ownFiles: (id: string) => [...own, 'files', id] as const,
  }
}

export type SurveysKeys = ReturnType<typeof surveysKeys>
