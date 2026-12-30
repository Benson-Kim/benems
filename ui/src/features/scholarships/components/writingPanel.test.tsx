import { Children, isValidElement, type ReactElement, type ReactNode } from 'react'
import { beforeEach, expect, it, vi } from 'vitest'
import { LeaveDialog } from '@/components/records/LeaveDialog'
import { openForm } from '@/lib/testFormState'
import { WritingPanel } from './WritingPanel'

const activity = vi.hoisted(() => ({ activity: {}, isSaving: false, isUnsaved: false, notice: null }))
vi.mock('react', async (importOriginal) => (await import('@/lib/testFormState')).keepingState(await importOriginal<typeof import('react')>()))
vi.mock('../hooks/panelActivity', async (importOriginal) => ({ ...(await importOriginal<typeof import('../hooks/panelActivity')>()), usePanelActivity: () => activity }))

type Panel = ReactElement<{ onClose: () => void; children: ReactNode }>
type Dialog = ReactElement<{ open: boolean; onStay: () => void; onLeave: () => void }>

function open() {
  const onClose = vi.fn()
  const draw = openForm(() => WritingPanel({ title: 'Rules', subtitle: '', width: '', onClose, children: null }) as never) as unknown as () => Panel
  const dialog = () => (Children.toArray(draw().props.children).find((child) => isValidElement(child) && child.type === LeaveDialog) as Dialog).props
  return { onClose, close: () => draw().props.onClose(), dialog }
}

beforeEach(() => void Object.assign(activity, { isSaving: false, isUnsaved: false }))

it('closes at once when nothing would be lost', () => {
  const panel = open()
  panel.close()
  expect(panel.onClose).toHaveBeenCalledOnce()
})

it('asks before unsaved text is lost, and closes only on a yes', () => {
  activity.isUnsaved = true
  const panel = open()
  panel.close()
  expect(panel.onClose).not.toHaveBeenCalled()
  expect(panel.dialog().open).toBe(true)
  panel.dialog().onStay()
  expect(panel.dialog().open).toBe(false)
  panel.close()
  panel.dialog().onLeave()
  expect(panel.onClose).toHaveBeenCalledOnce()
})

it('stays open while a save is running', () => {
  Object.assign(activity, { isSaving: true, isUnsaved: true })
  const panel = open()
  panel.close()
  expect(panel.onClose).not.toHaveBeenCalled()
  expect(panel.dialog().open).toBe(false)
})
