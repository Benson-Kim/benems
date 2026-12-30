import { apiErrorCode, apiErrorMessage, fileFetch, recordRequest } from '@/lib/apiClient'
import { apiBaseUrl } from '@/lib/apiMode'
import { StepUpRequiredError, UserFacingError } from '@/lib/errors'
import { createFileTransport } from '@/lib/records/fileTransport'
import type { StoredFile } from '@/lib/records/files'
import { createTransport, segment, withQuery } from '@/lib/records/transport'
import { NotFoundError } from '@/lib/storeTypes'
import type { Answers, CursorPage, Definition, Figure, OwnSurvey, Place, SurveysApi } from './types'

export const PAGE_SIZE = 25
const RESULTS_TYPE = 'text/csv;charset=utf-8'
const EVIDENCE = 'survey_evidence'
const ASSIGNMENT = 'survey_assignment'

interface GrantRow {
  scope_type: string
  scope_id: string | null
  scope_ref: string
  revoked_at: string | null
}

/** Leaves steps out when there are none, because a server that does not know them refuses even an empty list. */
const written = ({ steps, ...definition }: Definition) => (steps.length ? { ...definition, steps } : definition)

export function createSurveysApi(baseUrl: string): SurveysApi {
  const { read, create, change } = createTransport(baseUrl)
  const files = createFileTransport(baseUrl)
  const page = <T>(path: string, query: Record<string, string | boolean>, cursor: string | null, signal?: AbortSignal) =>
    read<CursorPage<T>>(withQuery(path, { ...query, limit: PAGE_SIZE, cursor }), signal)
  const item = (id: string) => `/survey-builder/question-bank/${segment(id)}`
  const instrument = (id: string) => `/survey-builder/instruments/${segment(id)}`
  const campaign = (id: string) => `/survey-campaigns/${segment(id)}`
  const answerSet = (id: string) => `/survey-submissions/${segment(id)}`
  const own = (id: string) => `/portal/surveys/${segment(id)}`

  // No Idempotency-Key: a remembered request could tie anonymous answers to an account. The version makes a repeat harmless.
  const sendAnswers = (method: 'PUT' | 'POST', path: string, answers: Answers, version: number) =>
    recordRequest<OwnSurvey>(baseUrl, path, { method, headers: { 'If-Match': `"${version}"` }, body: JSON.stringify({ answers }) })

  return {
    listBankItems: (query, cursor, signal) => page('/survey-builder/question-bank', query, cursor, signal),
    listBankVersions: (id, cursor, signal) => page(`${item(id)}/versions`, {}, cursor, signal),
    createBankItem: (input, options) => create('/survey-builder/question-bank', input, options),
    renameBankItem: (id, name, options) => change('PATCH', item(id), { name }, options),
    rewordBankItem: (id, question, options) => change('POST', `${item(id)}/versions`, { question }, options),
    archiveBankItem: (id, reason, options) => change('POST', `${item(id)}/archive`, { reason }, options),
    restoreBankItem: (id, options) => change('POST', `${item(id)}/restore`, {}, options),

    checkDefinition: (definition, signal) =>
      recordRequest(
        baseUrl,
        '/survey-builder/validate',
        { method: 'POST', body: JSON.stringify({ definition: written(definition) }), ...(signal ? { signal } : {}) },
        { savesNothing: true },
      ),
    listFigures: async (signal) => (await read<{ items: Figure[] }>('/survey-builder/figures', signal)).items,
    listInstruments: (cursor, signal) => page('/survey-builder/instruments', {}, cursor, signal),
    getInstrument: (id, signal) => read(instrument(id), signal),
    getVersion: (id, versionId, signal) => read(`${instrument(id)}/versions/${segment(versionId)}`, signal),
    createInstrument: (input, options) => create('/survey-builder/instruments', { ...input, definition: written(input.definition) }, options),
    saveDraft: (id, definition, options) => change('PUT', `${instrument(id)}/draft`, { definition: written(definition) }, options),
    discardDraft: (id, options) => change('POST', `${instrument(id)}/discard-draft`, {}, options),
    publish: (id, options) => change('POST', `${instrument(id)}/publish`, {}, options),
    clone: (id, input, options) => create(`${instrument(id)}/clone`, input, options),
    retireVersion: (id, versionId, options) => change('POST', `${instrument(id)}/versions/${segment(versionId)}/retire`, {}, options),

    listCampaigns: (status, cursor, signal) => page('/survey-campaigns', { status }, cursor, signal),
    getCampaign: (id, signal) => read(campaign(id), signal),
    createCampaign: (input, options) => create('/survey-campaigns', input, options),
    updateCampaign: (id, changes, options) => change('PATCH', campaign(id), changes, options),
    deleteCampaign: (id, options) => change('DELETE', campaign(id), undefined, options),
    countAudience: (id, signal) => read(`${campaign(id)}/audience`, signal),
    openCampaign: (id, options) => change('POST', `${campaign(id)}/open`, {}, options),
    closeCampaign: (id, options) => change('POST', `${campaign(id)}/close`, {}, options),
    getResults: (id, signal) => read(`${campaign(id)}/results`, signal),
    downloadResults: async (id) => {
      const { status, body, bytes } = await fileFetch(baseUrl, `${campaign(id)}/export`, { method: 'POST', body: '{}' })
      if (bytes) return new Blob([bytes], { type: RESULTS_TYPE })
      const code = apiErrorCode(body)
      if (code === 'step_up_required') throw new StepUpRequiredError()
      if (status === 404) throw new NotFoundError()
      throw new UserFacingError(apiErrorMessage(body) ?? 'The results could not be downloaded. Try again.', { code })
    },
    listAnswerSets: (id, cursor, signal) => page(`${campaign(id)}/submissions`, {}, cursor, signal),
    getAnswerSet: (id, signal) => read(answerSet(id), signal),
    listRemarks: (id, cursor, signal) => page(`${answerSet(id)}/notes`, {}, cursor, signal),
    addRemark: (id, body, options) => create(`${answerSet(id)}/notes`, { body }, options),
    listPlaces: async (signal) => {
      const { grants } = await read<{ grants: GrantRow[] }>('/me', signal)
      const places = new Map<string, Place>()
      for (const { scope_type: type, scope_id, scope_ref, revoked_at } of grants) {
        if (!revoked_at) places.set(`${type}:${scope_id ?? ''}`, { id: scope_id ?? '', type, name: scope_id ? scope_ref : 'Whole organization' })
      }
      return [...places.values()]
    },

    listOwnSurveys: (cursor, signal) => page('/portal/surveys', {}, cursor, signal),
    getOwnSurvey: (id, signal) => read(own(id), signal),
    saveOwnAnswers: (id, answers, version) => sendAnswers('PUT', `${own(id)}/draft`, answers, version),
    sendOwnAnswers: (id, answers, version) => sendAnswers('POST', `${own(id)}/submit`, answers, version),
    listOwnFiles: async (surveyId, signal) => (await read<CursorPage<StoredFile>>(withQuery('/documents', { purpose: EVIDENCE, subject_type: ASSIGNMENT, subject_id: surveyId, limit: 100 }), signal)).items,
    addFile: (surveyId, fileName, options) => files.add(EVIDENCE, fileName, { subject_type: ASSIGNMENT, subject_id: surveyId }, options),
    sendFile: files.send,
    getFile: files.get,
    openFile: (id) => files.open(id, 'file'),
  }
}

export const surveysApi: SurveysApi = createSurveysApi(apiBaseUrl)
