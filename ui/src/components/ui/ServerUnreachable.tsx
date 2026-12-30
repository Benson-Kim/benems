import { useState } from 'react'
import { CloudOff } from 'lucide-react'
import { Button } from '@/components/ui/Button'
import { EmptyState } from '@/components/ui/EmptyState'

const unreachableText = {
  waiting: 'There is no answer from the server. This does not sign you out. Check your connection, then try again.',
  trying: 'Asking the server again…',
  failedAgain: 'There is still no answer. Wait a moment, then try again.',
} as const

/** Stands in for the whole app until the server has said who is signed in. */
export function ServerUnreachable({ retry }: Readonly<{ retry: () => Promise<unknown> }>) {
  const [state, setState] = useState<keyof typeof unreachableText>('waiting')
  const isTrying = state === 'trying'
  const tryAgain = async () => {
    if (isTrying) return
    setState('trying')
    // When the server answers, the app takes this page's place
    await retry()
    setState('failedAgain')
  }
  return (
    <main className="flex min-h-screen items-center justify-center p-6">
      <EmptyState
        icon={CloudOff}
        title="The server cannot be reached"
        actions={
          // Not disabled while it tries, since that would take the focus away from the keyboard
          <Button variant="primary" aria-disabled={isTrying} onClick={() => void tryAgain()}>
            Try again
          </Button>
        }
      >
        <span role="alert">{unreachableText[state]}</span>
      </EmptyState>
    </main>
  )
}
