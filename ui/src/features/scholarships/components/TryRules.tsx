import { useMemo, useState } from 'react'
import { StatusPill } from '@/components/ui/StatusPill'
import { rulesProblem, settledRules } from '../model/rubricDrafts'
import { accepts, readRubric, type KnownFact } from '../model/rubricPreview'
import type { FactSpec, FactValue, GateNode, Rules } from '../model/rubricTypes'
import { factName, gateOutcomes, percent, reasonName } from '../model/rubricWords'
import { Section } from './parts'
import { FactValueField } from './ruleFields'

function factsIn(node: GateNode): string[] {
  if ('args' in node) return node.args.flatMap(factsIn)
  return 'arg' in node ? factsIn(node.arg) : [node.fact]
}

/** Judges a made-up applicant in the browser, so the effect of a change shows at once and no record is read. */
export function TryRules({ rules, facts }: Readonly<{ rules: Rules; facts: readonly FactSpec[] }>) {
  const [answers, setAnswers] = useState<Readonly<Record<string, FactValue | null>>>({})
  const asked = new Set([...factsIn(rules.gates), ...rules.parameters.map((one) => one.fact)])
  const specs = facts.filter((spec) => asked.has(spec.key))
  const problem = rulesProblem(rules, facts)
  const result = useMemo(() => {
    if (problem) return null
    const { gates, parameters } = settledRules(rules)
    const known = new Map<string, KnownFact>()
    for (const spec of facts) {
      const value = answers[spec.key]
      if (accepts(spec, value)) known.set(spec.key, { value, verified: spec.source === 'VERIFIED' })
    }
    return readRubric(gates, parameters, facts).evaluate(known)
  }, [problem, rules, facts, answers])

  return (
    <Section title="Try on a made-up applicant">
      <p className="text-xs text-ink-soft">Worked out in this browser. Leave a fact empty to see what happens when it is not known.</p>
      <div className="grid gap-3 sm:grid-cols-2">
        {specs.map((spec) => (
          <FactValueField
            key={spec.key}
            label={factName(spec)}
            spec={spec}
            value={answers[spec.key] ?? null}
            mayBeUnknown
            onChange={(value) => setAnswers({ ...answers, [spec.key]: value })}
          />
        ))}
      </div>
      <div role="status" className="space-y-2 text-sm text-ink">
        {problem && <p className="text-ink-soft">Finish the rules first. {problem}</p>}
        {result && (
          <>
            <p className="flex flex-wrap items-center gap-2">
              <StatusPill {...gateOutcomes[result.outcome]} />
              Score: {percent(result.total_score_bps)}
            </p>
            {result.reason_codes.length > 0 && <p className="text-xs text-ink-soft">{result.reason_codes.map((code) => reasonName(code, facts)).join('; ')}</p>}
          </>
        )}
      </div>
    </Section>
  )
}
