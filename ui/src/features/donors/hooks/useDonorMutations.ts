import { useQueryClient } from '@tanstack/react-query'
import { useWrite } from '@/components/records/useWrite'
import { wordsFor, type FailureWords } from '@/lib/records/failures'
import { donorsApi } from '../api/donorsApi'
import type { CardInput, ConsentInput, Donor, DonorInput, MilestoneInput, PolicyInput, ProgrammeInput, WriteOptions } from '../api/types'
import { useDonorsKeys } from './queries'

const DONOR = wordsFor('donor')
const PROGRAMME = wordsFor('programme')
const FIGURES = wordsFor('draft')
const POLICY = wordsFor('policy')
const CARD = wordsFor('card')
const ANSWER = wordsFor('request')

interface Step {
  intent: readonly unknown[]
  fallback: string
  words: FailureWords
  stepUp?: boolean
}

type Done = () => void

function useDonorsWrite(purpose: string) {
  const client = useQueryClient()
  const { all } = useDonorsKeys()
  const { save, ...form } = useWrite(purpose)
  const refresh = () => client.invalidateQueries({ queryKey: all })
  const send = <T>(step: Step, call: (options: WriteOptions) => Promise<T>, onSaved?: Done) =>
    save<T>({ ...step, send: (key) => call({ key }), settle: refresh, onStale: () => void refresh() }, onSaved)
  return { form, send }
}

export function useDonorMutations() {
  const { form, send } = useDonorsWrite('Change a donor')
  return {
    form,
    create: (input: DonorInput, onSaved: Done) =>
      send({ intent: ['create', input], fallback: 'The donor could not be added. Try again.', words: DONOR }, (options) => donorsApi.createDonor(input, options), onSaved),
    update: ({ id, version }: Donor, changes: Partial<DonorInput>, onSaved: Done) =>
      send(
        { intent: ['update', id, version, changes], fallback: 'The donor could not be changed. Try again.', words: DONOR },
        ({ key }) => donorsApi.updateDonor(id, changes, { key, version }),
        onSaved,
      ),
    archive: ({ id, version }: Donor, reason: string, onSaved: Done) =>
      send(
        { intent: ['archive', id, version, reason], fallback: 'The donor could not be closed. Try again.', words: DONOR },
        ({ key }) => donorsApi.archiveDonor(id, reason, { key, version }),
        onSaved,
      ),
    setNamedSponsorship: ({ id, version }: Donor, policyId: string | null, onSaved: Done) =>
      send(
        { intent: ['named', id, version, policyId], fallback: 'This could not be saved. Try again.', words: DONOR, stepUp: true },
        ({ key }) => donorsApi.setNamedSponsorship(id, policyId, { key, version }),
        onSaved,
      ),
  }
}

export function useProgrammeMutations(donorId: string) {
  const { form, send } = useDonorsWrite('Change what a donor pays for')
  return {
    form,
    fund: (input: ProgrammeInput, onSaved: Done) =>
      send({ intent: [donorId, input], fallback: 'The programme could not be added. Try again.', words: DONOR }, (options) => donorsApi.fundProgramme(donorId, input, options), onSaved),
    end: (programmeId: string, day: string, onSaved: Done) =>
      send(
        { intent: ['end', programmeId, day], fallback: 'The support could not be ended. Try again.', words: PROGRAMME },
        (options) => donorsApi.endFunding(donorId, programmeId, day, options),
        onSaved,
      ),
    addMilestone: (programmeId: string, input: MilestoneInput, onSaved: Done) =>
      send(
        { intent: ['milestone', programmeId, input], fallback: 'The milestone could not be added. Try again.', words: PROGRAMME },
        (options) => donorsApi.addMilestone(donorId, programmeId, input, options),
        onSaved,
      ),
    reach: (milestoneId: string, day: string) =>
      send({ intent: ['reach', milestoneId, day], fallback: 'The milestone could not be marked. Try again.', words: PROGRAMME }, (options) =>
        donorsApi.reachMilestone(donorId, milestoneId, day, options),
      ),
  }
}

export function useSnapshotMutations(donorId: string) {
  const { form, send } = useDonorsWrite('Decide on figures for a donor')
  const steps = { publish: donorsApi.publishSnapshot, discard: donorsApi.discardSnapshot }
  return {
    form,
    prepare: (programmeId: string) =>
      send({ intent: ['prepare', donorId, programmeId], fallback: 'The figures could not be prepared. Try again.', words: PROGRAMME }, (options) =>
        donorsApi.prepareSnapshot(donorId, programmeId, options),
      ),
    decide: (snapshotId: string, step: 'publish' | 'discard', onSaved: Done) =>
      send(
        { intent: [step, snapshotId], fallback: 'This could not be saved. Try again.', words: FIGURES, stepUp: step === 'publish' },
        (options) => steps[step](donorId, snapshotId, options),
        onSaved,
      ),
  }
}

export function usePolicyMutations() {
  const { form, send } = useDonorsWrite('Decide on a sponsorship policy')
  const steps = { approve: donorsApi.approvePolicy, end: donorsApi.endPolicy }
  return {
    form,
    propose: (input: PolicyInput, onSaved: Done) =>
      send({ intent: [input], fallback: 'The policy could not be proposed. Try again.', words: POLICY, stepUp: true }, (options) => donorsApi.proposePolicy(input, options), onSaved),
    decide: (id: string, step: 'approve' | 'end', onSaved: Done) =>
      send({ intent: [step, id], fallback: 'This could not be saved. Try again.', words: POLICY, stepUp: true }, (options) => steps[step](id, options), onSaved),
  }
}

export function useCardMutations(donorId: string) {
  const { form, send } = useDonorsWrite('Decide on a sponsorship card')
  const steps = { approve: donorsApi.approveCard, withdraw: donorsApi.withdrawCard }
  return {
    form,
    prepare: (input: CardInput, onSaved: Done) =>
      send({ intent: [donorId, input], fallback: 'The card could not be prepared. Try again.', words: CARD }, (options) => donorsApi.prepareCard(donorId, input, options), onSaved),
    decide: (id: string, step: 'approve' | 'withdraw', onSaved: Done) =>
      send(
        { intent: [step, id], fallback: 'This could not be saved. Try again.', words: CARD, stepUp: step === 'approve' },
        (options) => steps[step](donorId, id, options),
        onSaved,
      ),
    endConsent: (beneficiaryId: string, onSaved: Done) =>
      send(
        { intent: ['end-consent', donorId, beneficiaryId], fallback: 'The consent could not be ended. Try again straight away.', words: CARD },
        (options) => donorsApi.endConsent(donorId, beneficiaryId, options),
        onSaved,
      ),
  }
}

export function useConsentMutations() {
  const { form, send } = useDonorsWrite('Decide what a donor may read about you')
  return {
    form,
    grant: (input: ConsentInput, onSaved: Done) =>
      send({ intent: ['grant', input], fallback: 'Your answer could not be saved. Try again.', words: ANSWER }, (options) => donorsApi.grantConsent(input, options), onSaved),
    revoke: (donorId: string, answerId: string, onSaved: Done) =>
      send(
        { intent: ['revoke', donorId, answerId], fallback: 'This could not be taken back. Try again straight away.', words: ANSWER },
        (options) => donorsApi.revokeConsent(donorId, options),
        onSaved,
      ),
  }
}

export const useOpenReport = () => donorsApi.openReport
