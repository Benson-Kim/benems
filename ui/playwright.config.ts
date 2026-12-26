import path from 'node:path'
import { defineConfig, devices } from '@playwright/test'
import { API_PORT, PAGE_ORIGIN, PAGE_PORT, PEOPLE_FILE, SOCKET_PORT } from './e2e/places'

const quoted = (text: string) => JSON.stringify(text)

/** Drives the built app, under the policy it is served with, against the real API on a database made for the run. */
export default defineConfig({
  testDir: './e2e',
  outputDir: './test-results',
  workers: 1,
  fullyParallel: false,
  forbidOnly: Boolean(process.env.CI),
  timeout: 60_000,
  expect: { timeout: 20_000 },
  reporter: 'list',
  // A trace would keep the messages and session of a test
  use: { ...devices['Desktop Chrome'], baseURL: PAGE_ORIGIN, trace: 'off', actionTimeout: 10_000 },
  webServer: [
    {
      command: `uv run --locked python -m tests.chat.browser_server ${API_PORT} ${SOCKET_PORT} ${PAGE_ORIGIN} ${quoted(PEOPLE_FILE)}`,
      cwd: path.resolve(import.meta.dirname, '../api'),
      url: `http://127.0.0.1:${SOCKET_PORT}/health/live`,
      timeout: 300_000,
    },
    {
      command: `pnpm exec vite build --outDir node_modules/.browser-tests && pnpm exec vite preview --outDir node_modules/.browser-tests --port ${PAGE_PORT}`,
      env: {
        VITE_API_BASE_URL: '/api/v1',
        VITE_DEV_PROXY_TARGET: `http://127.0.0.1:${API_PORT}`,
        VITE_DEV_SOCKET_TARGET: `http://127.0.0.1:${SOCKET_PORT}`,
      },
      url: PAGE_ORIGIN,
      timeout: 120_000,
      reuseExistingServer: !process.env.CI,
    },
  ],
})
