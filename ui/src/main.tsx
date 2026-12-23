import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'
import { authApi } from './lib/authApi'

const rootElement = document.getElementById('root')
if (!rootElement) {
  throw new Error('Root element #root not found')
}

const root = createRoot(rootElement)
// Resume a still-valid server session before the first route decides between the app and the sign-in page
void authApi.restoreSession().finally(() =>
  root.render(
    <StrictMode>
      <App />
    </StrictMode>,
  ),
)
