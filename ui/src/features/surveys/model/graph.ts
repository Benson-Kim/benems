import type { Definition, Problem } from '../api/types'
import { dependencies } from './logic'

export interface GraphNode {
  id: string
  /** The question's place in the survey, from 1. */
  number: number
  label: string
  level: number
  row: number
  isBroken: boolean
}

export interface GraphEdge {
  from: string
  to: string
  /** Whether the answer decides if the question is shown, or is only repeated in its text. */
  decides: boolean
}

export interface Graph {
  nodes: GraphNode[]
  edges: GraphEdge[]
  /** Questions that nothing leads to and that lead nowhere, so they are not drawn. */
  alone: number
}

/**
 * The questions that depend on each other, each one level after the last question it reads. A question that reads a
 * later one, which is a fault, stays on the level it has so far.
 */
export function graphOf(definition: Definition, problems: readonly Problem[]): Graph {
  const reads = dependencies(definition)
  const edges = [...reads].flatMap(([to, { condition, text }]) => [...new Set([...condition, ...text])].map((from) => ({ from, to, decides: condition.has(from) })))
  const linked = new Set(edges.flatMap(({ from, to }) => [from, to]))
  const broken = new Set(problems.map(({ question_id }) => question_id))
  const levels = new Map<string, number>()
  const rows: number[] = []
  const nodes = definition.questions.flatMap(({ id, label }, index) => {
    if (!linked.has(id)) return []
    const level = Math.max(0, ...edges.filter(({ to }) => to === id).map(({ from }) => (levels.get(from) ?? -1) + 1))
    levels.set(id, level)
    const row = rows[level] ?? 0
    rows[level] = row + 1
    return [{ id, number: index + 1, label, level, row, isBroken: broken.has(id) }]
  })
  return { nodes, edges, alone: definition.questions.length - nodes.length }
}
