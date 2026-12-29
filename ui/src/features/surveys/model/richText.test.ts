import { describe, expect, it } from 'vitest'
import type { RichText, TextRun } from '../api/types'
import { aDefinition, aRun } from '../testRecords'
import { fillRuns, namesFigure } from './figures'
import { isAllowedLink, lengthOf, linesOf, linkFrom } from './richText'

interface Vectors {
  links: { allowed: string[]; refused: string[] }
  figures: { name: string; runs: Partial<TextRun>[]; filled: Partial<TextRun>[] }[]
  words: Record<string, string>
}

const files = import.meta.glob<string>('../../../../../api/apps/surveys/domain/fixtures/rich_text_vectors.json', { query: '?raw', import: 'default', eager: true })
const { links, figures, words } = JSON.parse(Object.values(files)[0]) as Vectors

describe('the cases the server is held to as well', () => {
  it.each(links.allowed)('allows a link to %j', (address) => expect(isAllowedLink(address)).toBe(true))
  it.each(links.refused)('refuses a link to %j', (address) => expect(isAllowedLink(address)).toBe(false))
  it.each(figures)('fills in a figure: $name', ({ runs, filled }) => {
    expect(fillRuns(runs.map(aRun), new Map(Object.entries(words)))).toEqual(filled.map(aRun))
  })
})

it.each([
  ['example.org', 'https://example.org'],
  [' example.org:8080/form?a=b ', 'https://example.org:8080/form?a=b'],
  ['help@example.org', 'mailto:help@example.org'],
  ['http://example.org', 'http://example.org'],
  ['javascript:alert(1)', null],
  ['javascript:a.b', null],
  ['user@example.org:pass@example.com', null],
  ['two words', null],
  ['word', null],
  ['', null],
])('reads %j as a link to %j', (typed, address) => expect(linkFrom(typed)).toBe(address))

it('counts the words of a document as the server does', () => {
  const text: RichText = {
    blocks: [
      { kind: 'heading', level: 2, runs: [aRun({ text: 'Hi 👋' })] },
      { kind: 'list', ordered: false, start: 1, items: [{ runs: [aRun({ text: 'a' }), aRun({ text: 'b', bold: true })], lists: [{ kind: 'list', ordered: true, start: 1, items: [{ runs: [aRun({ text: 'c' })], lists: [] }] }] }] },
    ],
  }
  expect(linesOf(text)).toEqual(['Hi 👋', 'ab', 'c'])
  expect([lengthOf(text), lengthOf(' four '), lengthOf('')]).toEqual([9, 4, 0])
})

it('counts the spaces at the ends of a formatted text, which are kept', () => {
  expect(lengthOf({ blocks: [{ kind: 'paragraph', runs: [aRun({ text: '  four  ' })] }] })).toBe(8)
})

it('finds a figure that is named across formatting', () => {
  const withRuns = (...texts: string[]) => ({ ...aDefinition(), introduction: { blocks: [{ kind: 'paragraph' as const, runs: texts.map((text, index) => aRun({ text, bold: index === 1 })) }] } })
  expect(namesFigure(withRuns('We help {helped', '_people}.'))).toBe(true)
  expect(namesFigure(withRuns('We help ', 'people.'))).toBe(false)
})
