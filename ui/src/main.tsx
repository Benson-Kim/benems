// First, so that the policy stands before any other module runs
import './lib/trustedTypes'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'
import { ServerUnreachable } from './components/ui/ServerUnreachable'
import { authApi } from './lib/authApi'
// Past the feature's index, which would bring the pages of conversations into the first download
import { watchWordLists } from './features/chat/api/wordList'

const rootElement = document.getElementById('root')
if (!rootElement) {
  throw new Error('Root element #root not found')
}

// A page restored from the back-forward cache would show the previous person's records after sign-out
window.addEventListener('pageshow', (event) => {
  if (event.persisted) window.location.reload()
})

watchWordLists()

const root = createRoot(rootElement)
// Resume a still-valid server session before the first route decides between the app and the sign-in page
async function start() {
  const session = await authApi.restoreSession()
  root.render(<StrictMode>{session === 'unreachable' ? <ServerUnreachable retry={start} /> : <App />}</StrictMode>)
}
void start()
