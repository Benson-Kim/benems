import { useMemo } from 'react'
import type { Definition, Problem } from '../api/types'
import { graphOf, type GraphNode } from '../model/graph'

const WIDTH = 168
const HEIGHT = 40
const ACROSS = 56
const DOWN = 14
const EDGE = 8
const LABEL_LENGTH = 22

const left = ({ level }: GraphNode) => EDGE + level * (WIDTH + ACROSS)
const top = ({ row }: GraphNode) => EDGE + row * (HEIGHT + DOWN)
const shortened = (label: string) => {
  const letters = Array.from(label)
  return letters.length > LABEL_LENGTH ? `${letters.slice(0, LABEL_LENGTH - 1).join('')}…` : label
}

interface Props {
  definition: Definition
  problems: readonly Problem[]
  /** Left out where the survey can only be read. */
  onOpen?: (id: string) => void
}

/** Which questions lead to which. A full line decides whether the next one is shown, a dashed one repeats an answer in its text. */
export function LogicMap({ definition, problems, onOpen }: Readonly<Props>) {
  const { nodes, edges, alone } = useMemo(() => graphOf(definition, problems), [definition, problems])
  const at = new Map(nodes.map((node) => [node.id, node]))
  const width = Math.max(0, ...nodes.map(left)) + WIDTH + EDGE
  const height = Math.max(0, ...nodes.map(top)) + HEIGHT + EDGE
  return (
    <div className="space-y-3">
      {nodes.length > 0 && (
        <div className="max-h-112 overflow-auto rounded-lg bg-surface-muted">
          <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="group" aria-label="How questions lead to each other">
            {edges.map(({ from, to, decides }) => {
              const start = at.get(from)
              const end = at.get(to)
              if (!start || !end) return null
              const [x1, y1, x2, y2] = [left(start) + WIDTH, top(start) + HEIGHT / 2, left(end), top(end) + HEIGHT / 2]
              return (
                <path
                  key={`${from}>${to}`}
                  d={`M${x1} ${y1}C${x1 + ACROSS / 2} ${y1} ${x2 - ACROSS / 2} ${y2} ${x2} ${y2}`}
                  strokeDasharray={decides ? undefined : '4 4'}
                  strokeWidth={1.5}
                  className={`fill-none ${end.isBroken ? 'stroke-danger' : 'stroke-action'}`}
                />
              )
            })}
            {nodes.map((node) => (
              <g
                key={node.id}
                role={onOpen ? 'button' : 'img'}
                tabIndex={onOpen ? 0 : undefined}
                aria-label={`Question ${node.number}: ${node.label}${node.isBroken ? ', has a problem' : ''}`}
                transform={`translate(${left(node)} ${top(node)})`}
                className={onOpen ? 'cursor-pointer' : undefined}
                onClick={() => onOpen?.(node.id)}
                onKeyDown={(e) => {
                  if (e.key !== 'Enter' && e.key !== ' ') return
                  e.preventDefault()
                  onOpen?.(node.id)
                }}
              >
                <rect width={WIDTH} height={HEIGHT} rx={8} className={`fill-surface ${node.isBroken ? 'stroke-danger' : 'stroke-line'}`} />
                <text x={10} y={HEIGHT / 2} dominantBaseline="central" className={`text-[0.6875rem] ${node.isBroken ? 'fill-danger' : 'fill-ink'}`}>
                  {`${node.number}. ${shortened(node.label || 'Untitled question')}`}
                </text>
              </g>
            ))}
          </svg>
        </div>
      )}
      <p className="text-xs text-ink-soft">
        {nodes.length > 0 && 'A full line decides whether the next question is shown. A dashed one repeats an answer in its text. '}
        {alone > 0 && `${alone} ${alone === 1 ? 'question is' : 'questions are'} always shown and ${alone === 1 ? 'leads' : 'lead'} nowhere else.`}
      </p>
    </div>
  )
}
