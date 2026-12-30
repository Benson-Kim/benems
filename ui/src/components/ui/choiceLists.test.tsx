import type { ReactNode } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { beforeEach, expect, it, vi } from 'vitest'
import { MultiSelect } from './MultiSelect'
import { Select } from './Select'

const popovers = vi.hoisted(() => [] as { fitsRoom?: boolean }[])
vi.mock('./Popover', () => ({
  Popover: (props: { fitsRoom?: boolean; trigger: ReactNode; children: ReactNode }) => {
    popovers.push(props)
    return (
      <>
        {props.trigger}
        {props.children}
      </>
    )
  },
}))

beforeEach(() => void popovers.splice(0))

it.each([
  ['one choice', <Select aria-label="Account" value="a" onChange={() => undefined}><option value="a">Petty cash</option></Select>],
  ['several choices', <MultiSelect label="Accounts" values={[]} options={[{ value: 'a', label: 'Petty cash' }]} onChange={() => undefined} />],
])('keeps the list of %s within the room around the field', (_, field) => {
  const drawn = renderToStaticMarkup(field)
  expect(popovers.map(({ fitsRoom }) => fitsRoom)).toEqual([true])
  expect(drawn).toContain('--popover-room')
})
