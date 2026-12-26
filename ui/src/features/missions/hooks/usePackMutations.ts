import { triggerDownload } from '@/lib/fileSave'
import { missionsApi } from '../api/missionsApi'
import type { OperationsPack } from '../api/types'
import { PACK_WORDS, TRIP_WORDS } from '../model/errors'
import { packFileName } from '../model/viewModels'
import { useMissionsWrite, type Saved } from './useMissionsWrite'

type Pack = Pick<OperationsPack, 'id' | 'event_id'>

/** Operations packs of one mission trip. Preparing and downloading one ask for a fresh sign-in check first. */
export function usePackMutations() {
  const { form, add } = useMissionsWrite('open an operations pack')
  return {
    form,
    prepare: (missionId: string, purpose: string, onSaved?: Saved<OperationsPack>) =>
      add(
        { intent: [missionId, 'prepare', purpose], fallback: 'The operations pack could not be prepared. Try again.', words: TRIP_WORDS, stepUp: true, onSaved },
        (options) => missionsApi.preparePack(missionId, purpose, options),
      ),
    download: (pack: Pack, tripCode: string, onSaved?: () => void) =>
      add(
        {
          intent: [pack.id, 'download'],
          fallback: 'The operations pack could not be downloaded. Try again.',
          words: PACK_WORDS,
          stepUp: true,
          onSaved: (file: Blob) => {
            triggerDownload(packFileName(tripCode), file)
            onSaved?.()
          },
        },
        () => missionsApi.downloadPack(pack),
      ),
    withdraw: (pack: Pack, onSaved?: Saved<OperationsPack>) =>
      add({ intent: [pack.id, 'withdraw'], fallback: 'The operations pack could not be withdrawn. Try again.', words: PACK_WORDS, onSaved }, (options) =>
        missionsApi.withdrawPack(pack, options),
      ),
  }
}
