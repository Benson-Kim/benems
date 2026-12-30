import type { ReactElement } from 'react'
import { describe, expect, it, vi } from 'vitest'
import type { Blank } from '../model/rubricTypes'
import { Hundredths } from './ruleFields'

const typed: { text?: string } = {}
vi.mock('react', async (importOriginal) => ({
  ...(await importOriginal<typeof import('react')>()),
  useState: (first: string) => [(typed.text ??= first), (text: string) => void (typed.text = text)],
}))

type Input = ReactElement<{ value: string; onChange: (event: { target: { value: string } }) => void }>

/** The field with its value held outside, as the form around it does. */
function field(value: Blank<number>) {
  const held = { value }
  delete typed.text
  const input = () => (Hundredths({ label: 'Points, %', value: held.value, min: 0, max: 10_000, onChange: (next) => void (held.value = next) }) as ReactElement<{ children: Input }>).props.children.props
  return { held, shown: () => input().value, type: (text: string) => input().onChange({ target: { value: text } }) }
}

describe('a percentage', () => {
  it('opens as people write it and changes nothing by itself', () => {
    const points = field(8250)
    expect([points.shown(), points.held.value]).toEqual(['82.5', 8250])
  })

  it('keeps what is typed on the way to a decimal', () => {
    const points = field(null)
    for (const [text, value] of [['12', 1200], ['12.', 1200], ['12.5', 1250]] as const) {
      points.type(text)
      expect([points.shown(), points.held.value]).toEqual([text, value])
    }
  })

  it('reads a comma as the decimal mark, never as nothing', () => {
    const points = field(null)
    points.type('7,5')
    expect([points.shown(), points.held.value]).toEqual(['7,5', 750])
  })

  it.each(['1,000', '7,555', '7.5.1', '101', '-1', ''])('takes nothing from "%s"', (text) => {
    const points = field(500)
    points.type(text)
    expect([points.shown(), points.held.value]).toEqual([text, null])
  })
})
