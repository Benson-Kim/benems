import js from '@eslint/js'
import globals from 'globals'
import reactHooks from 'eslint-plugin-react-hooks'
import reactRefresh from 'eslint-plugin-react-refresh'
import tseslint from 'typescript-eslint'
import { defineConfig, globalIgnores } from 'eslint/config'

const restrict = (...patterns) => ({ '@typescript-eslint/no-restricted-imports': ['error', { patterns }] })

const throughTheDoor = { regex: '^@/features/(missions|scholarships|teams)/.+', message: 'Import a feature only from its index.' }
const typesOnly = { regex: '^\\.\\./api/', allowTypeImports: true, message: 'Only types may come from the api layer here. Go through a hook.' }
const noReact = { regex: '^(react|react-dom|react-router-dom|@tanstack/react-query)(/|$)|^@/components/', message: 'This layer works without the interface.' }
const noTransport = { regex: '^@/lib/(apiClient|mockStore|records/transport)$', message: 'Only the api layer reads or saves records.' }
const upward = (...layers) => ({ regex: `^\\.\\./(${layers.join('|')})/`, message: 'Layers depend downwards: components, hooks, api, model.' })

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
    rules: restrict(throughTheDoor),
  },
  {
    files: ['src/features/{missions,scholarships,teams}/model/**'],
    rules: restrict(throughTheDoor, noReact, noTransport, typesOnly, upward('hooks', 'components')),
  },
  {
    files: ['src/features/{missions,scholarships,teams}/api/**'],
    rules: restrict(throughTheDoor, noReact, upward('hooks', 'components')),
  },
  {
    files: ['src/features/{missions,scholarships,teams}/hooks/**'],
    rules: restrict(throughTheDoor, noTransport, upward('components')),
  },
  {
    files: ['src/features/{missions,scholarships,teams}/components/**'],
    ignores: ['**/*.test.tsx'],
    rules: restrict(throughTheDoor, noTransport, typesOnly),
  },
])
