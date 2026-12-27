import { UserFacingError } from '@/lib/errors'
import { triggerDownload } from '@/lib/fileSave'
import { chatApi } from '../api/chatApi'
import type { MinorPolicy, Report, ReportStatus } from '../api/types'
import { inspect } from '../model/fileInspection'
import { useChatKeys } from './useChat'
import { useChatWrite } from './useChatWrite'

/** What a safeguarding custodian does with a report. */
export function useCaseSteps(purpose: string) {
  const keys = useChatKeys()
  const { form, run } = useChatWrite(purpose)
  const refresh = [keys.allReports]
  const record = 'report'
  return {
    form,
    read: (id: string, onSaved: (report: Report) => void) =>
      run({ intent: ['read', id], send: () => chatApi.getReport(id), refresh: [], record, fallback: 'The report could not be opened. Try again.', onSaved }),
    move: (id: string, status: ReportStatus, outcome: string, onSaved: (report: Report) => void) =>
      run({ intent: ['move', id, status, outcome], stepUp: true, send: () => chatApi.moveReport(id, status, outcome), refresh, record, fallback: 'The report could not be changed. Try again.', onSaved }),
    saveFile: (reportId: string, fileId: string) =>
      run({
        intent: ['file', fileId],
        send: async () => {
          const bytes = await chatApi.getEvidence(reportId, fileId)
          const found = inspect(bytes)
          if (!found.safe) throw new UserFacingError(found.reason)
          triggerDownload(`reported-file.${found.type.split('/')[1]}`, new Blob([bytes], { type: found.type }))
        },
        refresh: [],
        record: 'file',
        fallback: 'The file could not be opened. Try again.',
      }),
    refer: (reportId: string, recipient: string, takesUnscanned: boolean, onSaved: () => void) =>
      run({ intent: ['refer', reportId, recipient, takesUnscanned], stepUp: true, send: () => chatApi.createReferral(reportId, recipient, takesUnscanned), refresh, record, fallback: 'The referral could not be proposed. Try again.', onSaved }),
    decideReferral: (id: string, approve: boolean) =>
      run({ intent: ['decide', id, approve], stepUp: true, send: () => chatApi.decideReferral(id, approve), refresh, record: 'referral', fallback: 'Your decision could not be saved. Try again.' }),
    collect: (id: string) =>
      run({
        intent: ['collect', id],
        stepUp: true,
        send: async () => triggerDownload(`referral-${id}.zip`, new Blob([await chatApi.getArchive(id)], { type: 'application/zip' })),
        refresh,
        record: 'referral',
        fallback: 'The archive could not be collected. Try again.',
      }),
    proposePolicy: (choice: MinorPolicy, assessment: string, onSaved: () => void) =>
      run({ intent: ['policy', choice, assessment], stepUp: true, send: () => chatApi.proposePolicy(choice, assessment), refresh: [keys.policies], record: 'rule', fallback: 'The change could not be proposed. Try again.', onSaved }),
    decidePolicy: (id: string, approve: boolean) =>
      run({ intent: ['policy', id, approve], stepUp: true, send: () => chatApi.decidePolicy(id, approve), refresh: [keys.policies], record: 'rule', fallback: 'Your decision could not be saved. Try again.' }),
  }
}
