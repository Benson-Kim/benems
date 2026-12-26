import { useEffect, useState } from 'react'
import { authApi } from '@/lib/authApi'
import { switchTabCompartment } from '@/lib/compartment'
import { errorText } from '@/lib/errors'
import { useSignedInUser } from '@/lib/session'
import type { OwnWorkspace } from '../api/types'
import { accessFor } from '../model/choosing'
import { useOwnWorkspaces } from './queries'

type Compartment =
  | { state: 'opening' }
  | { state: 'closed' }
  | { state: 'failed'; message: string; retry: () => void }
  /** Requests now go out under the access of this committee. */
  | { state: 'open'; workspace: OwnWorkspace }

/** Someone may have joined the committee after this page loaded, so a grant this tab does not know is looked up once. */
async function moveTo(grantId: string) {
  try {
    switchTabCompartment(grantId)
  } catch {
    await authApi.refreshIdentity()
    switchTabCompartment(grantId)
  }
}

/** Puts the tab under the access that opens the committee at this address, before anything of the committee is read. */
export function useWorkspaceCompartment(slug: string, picked: string | null): Compartment {
  const { activeGrantId } = useSignedInUser()
  const own = useOwnWorkspaces()
  const [problem, setProblem] = useState<{ grantId: string; message: string } | null>(null)
  const workspace = own.data ? accessFor(own.data, slug, activeGrantId, picked) : null
  const wanted = workspace && workspace.grant_id !== activeGrantId ? workspace.grant_id : null

  const hasFailed = wanted !== null && problem?.grantId === wanted

  useEffect(() => {
    if (!wanted || hasFailed) return
    moveTo(wanted).catch((err: unknown) => setProblem({ grantId: wanted, message: errorText(err, 'This committee could not be opened. Try again.') }))
  }, [wanted, hasFailed])

  const retry = () => {
    // The list comes first: when the seat has ended, asking for its access again would only fail again
    void own.refetch().then(() => setProblem(null))
  }
  if (hasFailed) return { state: 'failed', message: problem.message, retry }
  if (own.isError && !own.data) return { state: 'failed', message: errorText(own.error, 'Your committees could not be loaded. Try again.'), retry }
  if (own.isPending || wanted) return { state: 'opening' }
  return workspace ? { state: 'open', workspace } : { state: 'closed' }
}
