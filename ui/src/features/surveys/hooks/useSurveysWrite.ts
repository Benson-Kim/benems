import { useQueryClient, type QueryKey } from '@tanstack/react-query'
import { useWrite } from '@/components/records/useWrite'
import { triggerDownload } from '@/lib/fileSave'
import type { FailureWords } from '@/lib/records/failures'
import type { SurveysKeys } from '../api/keys'
import { surveysApi } from '../api/surveysApi'
import type { BankItem, Campaign, CampaignInput, CampaignTerms, ChangeOptions, Definition, Instrument, Question, Remark, Scope, WriteOptions } from '../api/types'
import { ANSWERS_WORDS, BANK_WORDS, CAMPAIGN_WORDS, SURVEY_WORDS } from '../model/errors'
import { useSurveysKeys } from './useSurveysKeys'

export interface Ref {
  id: string
  version: number
}
export type Saved<T> = (saved: T) => void

interface Step<T> {
  intent: readonly unknown[]
  fallback: string
  words: FailureWords
  stepUp?: boolean
  /** Where the answer itself is shown at once, before anything is read again. */
  shownAt?: (saved: T) => QueryKey
  onSaved?: Saved<T>
}

/** `area` is what a save can have changed, read again afterwards. */
function useStaffWrite(purpose: string, area: (keys: SurveysKeys) => QueryKey = (keys) => keys.staff) {
  const client = useQueryClient()
  const keys = useSurveysKeys()
  const queryKey = area(keys)
  const { save, ...form } = useWrite(purpose)
  const refresh = () => void client.invalidateQueries({ queryKey })

  const add = <T>(step: Step<T>, send: (options: WriteOptions) => Promise<T>) =>
    save<T>(
      {
        ...step,
        send: (key) => send({ key }),
        settle: async (saved) => {
          // A read already on its way could bring the older record back.
          await client.cancelQueries({ queryKey })
          if (step.shownAt) client.setQueryData(step.shownAt(saved), saved)
          refresh()
        },
        onStale: refresh,
      },
      step.onSaved,
    )
  const change = <T>({ id, version }: Ref, step: Step<T>, send: (options: ChangeOptions) => Promise<T>) =>
    add({ ...step, intent: [id, version, ...step.intent] }, ({ key }) => send({ key, version }))
  return { keys, form, add, change }
}

/** Changes to the question bank. */
export function useBankMutations() {
  const { form, add, change } = useStaffWrite('change the question bank')
  const words = BANK_WORDS
  return {
    form,
    create: (input: { name: string; question: Question } & Scope, onSaved?: Saved<BankItem>) =>
      add({ intent: ['add', input], fallback: 'The question could not be added. Try again.', words, onSaved }, (options) => surveysApi.createBankItem(input, options)),
    /** A new name, a new wording or both. The key belongs to each address apart, so a repeat after half of it was saved does no harm. */
    edit: (item: BankItem, { name, question }: { name?: string; question?: Question }, onSaved?: Saved<BankItem>) =>
      change(item, { intent: ['edit', name, question], fallback: 'The question could not be saved. Try again.', words, onSaved }, async (options) => {
        const renamed = name === undefined ? item : await surveysApi.renameBankItem(item.id, name, options)
        return question === undefined ? renamed : surveysApi.rewordBankItem(item.id, question, { ...options, version: renamed.version })
      }),
    archive: (ref: Ref, reason: string, onSaved?: Saved<BankItem>) =>
      change(ref, { intent: ['archive', reason], fallback: 'The question could not be archived. Try again.', words, onSaved }, (options) => surveysApi.archiveBankItem(ref.id, reason, options)),
    restore: (ref: Ref, onSaved?: Saved<BankItem>) =>
      change(ref, { intent: ['restore'], fallback: 'The question could not be restored. Try again.', words, onSaved }, (options) => surveysApi.restoreBankItem(ref.id, options)),
  }
}

/** Changes to one survey and its versions. */
export function useInstrumentMutations() {
  const { keys, form, add, change } = useStaffWrite('change this survey')
  const step = (intent: readonly unknown[], fallback: string, onSaved?: Saved<Instrument>): Step<Instrument> => ({
    intent,
    fallback,
    words: SURVEY_WORDS,
    shownAt: ({ id }) => keys.instrument(id),
    onSaved,
  })
  return {
    form,
    create: (input: { code: string; definition: Definition } & Scope, onSaved?: Saved<Instrument>) =>
      add(step(['add', input], 'The survey could not be added. Try again.', onSaved), (options) => surveysApi.createInstrument(input, options)),
    clone: (id: string, input: { code: string; version_id: string } & Scope, onSaved?: Saved<Instrument>) =>
      add(step([id, 'copy', input], 'The survey could not be copied. Try again.', onSaved), (options) => surveysApi.clone(id, input, options)),
    saveDraft: (ref: Ref, definition: Definition, onSaved?: Saved<Instrument>) =>
      change(ref, step(['draft', definition], 'The draft could not be saved. Try again.', onSaved), (options) => surveysApi.saveDraft(ref.id, definition, options)),
    discardDraft: (ref: Ref, onSaved?: Saved<Instrument>) =>
      change(ref, step(['discard'], 'The draft could not be discarded. Try again.', onSaved), (options) => surveysApi.discardDraft(ref.id, options)),
    publish: (ref: Ref, onSaved?: Saved<Instrument>) =>
      change(ref, step(['publish'], 'The survey could not be published. Try again.', onSaved), (options) => surveysApi.publish(ref.id, options)),
    retire: (ref: Ref, versionId: string, onSaved?: Saved<Instrument>) =>
      change(ref, step(['retire', versionId], 'The version could not be retired. Try again.', onSaved), (options) => surveysApi.retireVersion(ref.id, versionId, options)),
  }
}

/** Changes to one campaign. */
export function useCampaignMutations() {
  const { keys, form, add, change } = useStaffWrite('download survey results')
  const step = (intent: readonly unknown[], fallback: string, onSaved?: Saved<Campaign>): Step<Campaign> => ({
    intent,
    fallback,
    words: CAMPAIGN_WORDS,
    shownAt: ({ id }) => keys.campaign(id),
    onSaved,
  })
  return {
    form,
    create: (input: CampaignInput, onSaved?: Saved<Campaign>) =>
      add(step(['add', input], 'The campaign could not be added. Try again.', onSaved), (options) => surveysApi.createCampaign(input, options)),
    update: (ref: Ref, changes: Partial<CampaignTerms>, onSaved?: Saved<Campaign>) =>
      change(ref, step(['update', changes], 'The campaign could not be saved. Try again.', onSaved), (options) => surveysApi.updateCampaign(ref.id, changes, options)),
    open: (ref: Ref, onSaved?: Saved<Campaign>) =>
      change(ref, step(['open'], 'The campaign could not be opened. Try again.', onSaved), (options) => surveysApi.openCampaign(ref.id, options)),
    close: (ref: Ref, onSaved?: Saved<Campaign>) =>
      change(ref, step(['close'], 'The campaign could not be closed. Try again.', onSaved), (options) => surveysApi.closeCampaign(ref.id, options)),
    remove: (ref: Ref, onSaved?: () => void) =>
      change<void>(ref, { intent: ['delete'], fallback: 'The campaign could not be deleted. Try again.', words: CAMPAIGN_WORDS, onSaved }, (options) => surveysApi.deleteCampaign(ref.id, options)),
    download: ({ id, title }: Pick<Campaign, 'id' | 'title'>) =>
      add(
        {
          intent: [id, 'download'],
          fallback: 'The results could not be downloaded. Try again.',
          words: CAMPAIGN_WORDS,
          stepUp: true,
          onSaved: (file: Blob) => triggerDownload(`${title} results.csv`, file),
        },
        () => surveysApi.downloadResults(id),
      ),
  }
}

export function useRemarkMutations(answerSetId: string) {
  const { form, add } = useStaffWrite('add a note', (keys) => keys.remarks(answerSetId))
  return {
    form,
    create: (body: string, onSaved?: Saved<Remark>) =>
      add({ intent: [answerSetId, body], fallback: 'The note could not be added. Try again.', words: ANSWERS_WORDS, onSaved }, (options) => surveysApi.addRemark(answerSetId, body, options)),
  }
}
