import { describe, expect, it } from 'vitest'

const sources = import.meta.glob<string>('/src/**/*.{ts,tsx}', { query: '?raw', import: 'default', eager: true })
const STATIC_IMPORT = /^(?:import|export)\s(?!type\b)[^;]*?from\s+['"]([^'"]+)['"]/gm

function resolve(from: string, target: string): string | null {
  if (!/^(@\/|\.)/.test(target)) return null
  const path = new URL(target.startsWith('@/') ? `/src/${target.slice(2)}` : target, `file://${from}`).pathname
  return [path, `${path}.ts`, `${path}.tsx`, `${path}/index.ts`, `${path}/index.tsx`].find((name) => name in sources) ?? null
}

/** Every file a page loads at once. What it only loads later, through `import()`, is left out. */
function loadedWith(...pages: string[]): Set<string> {
  const seen = new Set<string>()
  const waiting = [...pages]
  for (let file = waiting.pop(); file !== undefined; file = waiting.pop()) {
    if (seen.has(file)) continue
    seen.add(file)
    for (const [, target] of sources[file].matchAll(STATIC_IMPORT)) {
      const next = resolve(file, target)
      if (next) waiting.push(next)
    }
  }
  return seen
}

describe('what a graduate’s browser downloads', () => {
  const pages = Object.keys(sources).filter((name) => /^\/src\/pages\/My[^/]*\.tsx$/.test(name) && !name.includes('.test.'))
  const SCORING = '/src/features/scholarships/model/rubricPreview.ts'

  it('never includes how applications are scored', () => {
    const loaded = loadedWith(...pages)
    expect(loaded).toContain('/src/features/scholarships/components/PortalEligibilityDrawer.tsx')
    expect(loaded).not.toContain(SCORING)
  })

  it('is checked by a walk that does find it from the staff panel', () => {
    expect(loadedWith('/src/features/scholarships/components/CycleRulesPanel.tsx')).toContain(SCORING)
  })
})
