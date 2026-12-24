import { useQueryClient } from '@tanstack/react-query'
import { teamsApi } from '../api/teamsApi'
import type { Duty, DutyChanges, DutyInput, HandoverInput, HandoverReceipt } from '../api/types'
import { DUTY_WORDS } from '../model/errors'
import { keepSaved, refreshAround, reload } from './refresh'
import { useTeamsKeys } from './useTeamsKeys'
import { useWrite } from './useWrite'

type Ref = Pick<Duty, 'id' | 'version'>

/** Changes to one duty. Each form uses its own. */
export function useDutyMutations() {
  const client = useQueryClient()
  const keys = useTeamsKeys()
  const { save, ...form } = useWrite('change this duty')
  const keep = (saved: Duty) => keepSaved(client, keys, keys.duty(saved.id), saved)
  const reloadOne = (id: string) => () => reload(client, keys, keys.duty(id))
  return {
    form,
    create: (input: DutyInput, onSaved?: (saved: Duty) => void) =>
      save(
        {
          intent: ['create', input],
          send: (key) => teamsApi.createDuty(input, { key }),
          settle: keep,
          onStale: () => refreshAround(client, keys),
          fallback: 'The duty could not be added. Try again.',
          words: DUTY_WORDS,
        },
        onSaved,
      ),
    update: ({ id, version }: Ref, changes: Partial<DutyChanges>, onSaved?: (saved: Duty) => void) =>
      save(
        {
          intent: [id, version, 'update', changes],
          send: (key) => teamsApi.updateDuty(id, changes, { key, version }),
          settle: keep,
          onStale: reloadOne(id),
          fallback: 'The duty could not be saved. Try again.',
          words: DUTY_WORDS,
        },
        onSaved,
      ),
    handOver: ({ id, version }: Ref, input: HandoverInput, onSaved?: (saved: HandoverReceipt) => void) =>
      save(
        {
          intent: [id, version, 'handover', input],
          send: (key) => teamsApi.handOverDuty(id, input, { key, version }),
          settle: (saved) => keep(saved.handed_over),
          onStale: reloadOne(id),
          fallback: 'The duty could not be handed over. Try again.',
          words: DUTY_WORDS,
        },
        onSaved,
      ),
  }
}
