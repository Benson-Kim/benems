import { useState } from 'react'
import { CloudOff } from 'lucide-react'
import { Button } from '@/components/ui/Button'
import { EmptyState } from '@/components/ui/EmptyState'

/** Stands in for the whole app until the server has said who is signed in. */
export function ServerUnreachable({ retry }: Readonly<{ retry: () => Promise<unknown> }>) {
  const [isTrying, setTrying] = useState(false)
  const tryAgain = async () => {
    if (isTrying) return
    setTrying(true)
    await retry()
    setTrying(false)
  }
  return (
    <main className="flex min-h-screen items-center justify-center p-6" role="alert">
      <EmptyState
        icon={CloudOff}
        title="The server cannot be reached"
        actions={
          // Not disabled while it tries, since that would take the focus away from the keyboard
          <Button variant="primary" aria-disabled={isTrying} onClick={() => void tryAgain()}>
            {isTrying ? 'Trying again…' : 'Try again'}
          </Button>
        }
      >
        This does not sign you out. Check your connection, then try again.
      </EmptyState>
    </main>
  )
}
