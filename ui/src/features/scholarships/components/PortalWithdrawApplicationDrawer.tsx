import { useState } from 'react'
import type { PortalAccess, PortalApplication } from '../api/types'
import { usePortalMutations } from '../hooks/usePortalScholarships'
import { MAX_REASON, reasonProblem } from '../model/validation'
import { portalWithdrawalConsequence } from '../model/viewModels'
import { TextField } from './parts'
import { PortalDrawer } from './PortalDrawer'

interface Props {
  access: PortalAccess
  cacheId: string
  application: PortalApplication
  onClose: () => void
}

export function PortalWithdrawApplicationDrawer({ access, cacheId, application, onClose }: Readonly<Props>) {
  const form = usePortalMutations(access, cacheId)
  const [reason, setReason] = useState('')
  const submit = () => {
    const problem = reasonProblem(reason, 'your reason')
    if (problem) form.refuse(problem)
    else form.move(application, { action: 'WITHDRAW', reason: reason.trim() }, onClose)
  }
  return (
    <PortalDrawer
      title="Withdraw your application"
      subtitle={`${application.cycle_label}, ${application.reference_code}`}
      action="Withdraw application"
      danger
      form={form}
      onSubmit={submit}
      onClose={onClose}
    >
      <p className="text-sm text-ink">{portalWithdrawalConsequence(application)}</p>
      <TextField label="Why are you withdrawing it?" hint="KenyaHELP staff read this." value={reason} onChange={setReason} maxLength={MAX_REASON} />
    </PortalDrawer>
  )
}
