import { renderToStaticMarkup } from 'react-dom/server'
import { expect, it } from 'vitest'
import type { Definition } from '../api/types'
import { aRun } from '../testRecords'
import { Introduction } from './Introduction'

const shown = (text: Definition['introduction']) => renderToStaticMarkup(<Introduction text={text} />)

it('shows plain text as it was typed', () => {
  expect(shown('First line\n\n  <b>1.</b> Second')).toBe('<p class="text-sm wrap-break-word whitespace-pre-wrap text-ink">First line\n\n  &lt;b&gt;1.&lt;/b&gt; Second</p>')
  expect(shown('')).toBe('')
})

it('shows headings, lists, bold, italics and links', () => {
  const page = shown({
    blocks: [
      { kind: 'heading', level: 2, runs: [aRun({ text: 'Welcome' })] },
      { kind: 'paragraph', runs: [aRun({ text: 'We help ' }), aRun({ text: '1,234', bold: true, italic: true })] },
      { kind: 'list', ordered: true, start: 3, items: [{ runs: [aRun({ text: 'Three' })], lists: [{ kind: 'list', ordered: false, start: 1, items: [{ runs: [aRun({ text: 'Inner' })], lists: [] }] }] }] },
      { kind: 'paragraph', runs: [aRun({ text: 'Ask', link: 'https://example.org' })] },
    ],
  })
  expect(page).toContain('<h2>Welcome</h2><p>We help <strong><em>1,234</em></strong></p><ol start="3"><li><p>Three</p><ul><li><p>Inner</p></li></ul></li></ol>')
  expect(page).toContain('<a href="https://example.org" target="_blank" rel="noopener noreferrer">Ask')
})

it('shows only the words of a link that is not allowed, and markup as words', () => {
  const page = shown({ blocks: [{ kind: 'paragraph', runs: [aRun({ text: '<img src=x>', link: 'javascript:alert(1)' })] }] })
  expect(page).toContain('<p>&lt;img src=x&gt;</p>')
  expect(page).not.toContain('<a')
})
