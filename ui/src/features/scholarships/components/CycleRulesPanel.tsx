import type { ScholarshipCycle } from '../api/types'
import { CycleRules } from './CycleRules'
import { WritingPanel } from './WritingPanel'

export function CycleRulesPanel({ cycle, onClose }: Readonly<{ cycle: ScholarshipCycle; onClose: () => void }>) {
  return (
    <WritingPanel
      onClose={onClose}
      title={`Scoring rules: ${cycle.label}`}
      subtitle="Who is eligible and what earns points. One person writes them, and another opens the cycle with them."
      width="max-w-3xl"
    >
      <CycleRules cycle={cycle} />
    </WritingPanel>
  )
}
