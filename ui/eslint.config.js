import { existsSync, readdirSync } from 'node:fs'
import js from '@eslint/js'
import globals from 'globals'
import reactHooks from 'eslint-plugin-react-hooks'
import reactRefresh from 'eslint-plugin-react-refresh'
import tseslint from 'typescript-eslint'
import { defineConfig, globalIgnores } from 'eslint/config'

const restrict = (...patterns) => ({ '@typescript-eslint/no-restricted-imports': ['error', { patterns }] })

// Every feature with an index, so a new one is held to its door from its first file
const featuresFolder = new URL('./src/features/', import.meta.url)
const closed = readdirSync(featuresFolder).filter((name) => existsSync(new URL(`${name}/index.ts`, featuresFolder)))

const throughTheDoor = { regex: `^@/features/(${closed.join('|')})/.+`, message: 'Import a feature only from its index.' }
const typesOnly = { regex: '^\\.\\./api/', allowTypeImports: true, message: 'Only types may come from the api layer here. Go through a hook.' }
const noReact = { regex: '^(react|react-dom|react-router-dom|@tanstack/react-query)(/|$)|^@/components/', message: 'This layer works without the interface.' }
const noTransport = { regex: '^@/lib/(apiClient|mockStore|records/(transport|fileTransport))$', message: 'Only the api layer reads or saves records.' }
const upward = (...layers) => ({ regex: `^\\.\\./(${layers.join('|')})/`, message: 'Layers depend downwards: components, hooks, api, model.' })

const throughTheBridge = { regex: '\\.worker(\\.[jt]s)?(\\?.*)?$|\\?(shared)?worker\\b', message: 'Reach the crypto worker through workerBridge.ts.' }
const noRubrics = { regex: '(^|/)rubricPreview(\\.|/|$)', message: 'A graduate never receives how applications are scored.' }
const everywhere = [throughTheDoor, throughTheBridge]

export default defineConfig([
  globalIgnores(['dist']),
  {
    files: ['**/*.{ts,tsx}'],
    extends: [
      js.configs.recommended,
      tseslint.configs.recommended,
      reactHooks.configs.flat.recommended,
      reactRefresh.configs.vite,
    ],
    languageOptions: {
      globals: globals.browser,
    },
  },
  {
    files: ['src/**/*.{ts,tsx}'],
    // Shared modules that every page loads. Going through the index would load the whole feature with them.
    ignores: ['src/lib/scholarships.ts', 'src/lib/missions.ts', 'src/lib/missionTypes.ts'],
    rules: restrict(...everywhere),
  },
  {
    files: ['src/features/*/model/**'],
    rules: restrict(...everywhere, noReact, noTransport, typesOnly, upward('hooks', 'components')),
  },
  {
    files: ['src/features/*/api/**'],
    rules: restrict(...everywhere, noReact, upward('hooks', 'components')),
  },
  {
    files: ['src/features/*/hooks/**'],
    rules: restrict(...everywhere, noTransport, upward('components')),
  },
  {
    files: ['src/features/*/components/**'],
    ignores: ['**/*.test.tsx'],
    rules: restrict(...everywhere, noTransport, typesOnly),
  },
  {
    files: ['src/features/*/components/**'],
    rules: {
      'no-eval': 'error',
      'no-implied-eval': 'error',
      'no-new-func': 'error',
      'no-restricted-globals': ['error', { name: 'localStorage', message: 'It outlives the session. Keep records in the query cache or on the server.' }],
      'no-restricted-properties': ['error', ...['window', 'globalThis', 'self'].map((object) => ({ object, property: 'localStorage', message: 'It outlives the session.' }))],
    },
  },
  {
    // What a graduate's browser downloads: the portal's pages, and the features and components only they use
    files: ['src/pages/My*.{ts,tsx}', 'src/features/portal/**', 'src/components/portal/**'],
    rules: restrict(...everywhere, noRubrics),
  },
  {
    files: ['src/features/*/components/Portal*.tsx'],
    ignores: ['**/*.test.tsx'],
    rules: restrict(...everywhere, noTransport, typesOnly, noRubrics),
  },
  {
    files: ['src/features/*/hooks/*Portal*.ts'],
    rules: restrict(...everywhere, noTransport, upward('components'), noRubrics),
  },
  {
    files: ['src/features/*/api/portal*.ts'],
    rules: restrict(...everywhere, noReact, upward('hooks', 'components'), noRubrics),
  },
  {
    files: ['src/**/*.{ts,tsx}'],
    ignores: ['**/workerBridge.ts'],
    rules: {
      'no-restricted-syntax': ['error', { selector: 'NewExpression[callee.name=/^(Shared)?Worker$/], NewExpression[callee.property.name=/^(Shared)?Worker$/]', message: 'Reach the crypto worker through workerBridge.ts.' }],
    },
  },
  {
    files: ['**/workerBridge.ts'],
    rules: restrict(throughTheDoor),
  },
])
