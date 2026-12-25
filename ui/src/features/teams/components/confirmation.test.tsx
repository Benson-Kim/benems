import { Children, isValidElement, type ReactElement, type ReactNode } from 'react'
import { createElement } from 'react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { STEP_UP_STILL_REFUSED } from '@/components/auth/useStepUpGate'
import { Button } from '@/components/ui/Button'
import { Modal } from '@/components/ui/Modal'
import { stubMemoryStorage } from '@/lib/testStorage'
import { signInSession, signOutSession } from '@/lib/session'
import { MEMBER_WORDS } from '../model/errors'
import { confirmArchiveMember, confirmDeleteMember, type Confirmation } from '../model/viewModels'
import { hookOnce } from '@/lib/records/testHooks'
import { aMember } from '../testRecords'
import { ConfirmActionDialog } from './ConfirmActionDialog'
import { ErrorNote } from './parts'
import { useMemberActions } from './useMemberActions'

type Props = Record<string, unknown> & { children?: ReactNode }

function find(node: ReactNode, type: unknown): ReactElement<Props>[] {
  return Children.toArray(node).flatMap((child) =>
    isValidElement<Props>(child)
      ? [...(child.type === type ? [child] : []), ...find(child.props.children, type), ...find(child.props.footer as ReactNode, type)]
      : [],
  )
}

const idle = { busy: false, error: null, isOutdated: false }

function dialog(asking: Confirmation | null, form = idle as Parameters<typeof ConfirmActionDialog>[0]['form']) {
  const onConfirm = vi.fn()
  const onClose = vi.fn()
  const tree = hookOnce(() => ConfirmActionDialog({ asking, form, onConfirm, onClose }))
  const [back, confirm] = find(tree, Button).map((button) => button.props as { disabled?: boolean; variant?: string; children?: ReactNode; onClick: () => void })
  const [modal] = find(tree, Modal).map((m) => m.props as unknown as Parameters<typeof Modal>[0])
  const [note] = find(tree, ErrorNote).map((n) => n.props.message)
  return { modal, back, confirm, note, onConfirm, onClose }
}

beforeEach(() => {
  stubMemoryStorage()
})
afterEach(() => {
  signOutSession()
  vi.unstubAllGlobals()
})

describe('the question asked before a step', () => {
  const removal = confirmDeleteMember(aMember())

  it('is closed until something is asked', () => {
    expect(dialog(null).modal.open).toBe(false)
    expect(dialog(removal).modal).toMatchObject({ open: true, title: 'Delete Amani Test for good?' })
  })

  it('confirms once it is answered', () => {
    const { confirm, onConfirm } = dialog(removal)
    expect(confirm).toMatchObject({ disabled: false, variant: 'danger' })
    confirm.onClick()
    expect(onConfirm).toHaveBeenCalledOnce()
  })

  it('sends nothing while a needed reason is missing', () => {
    const { confirm, onConfirm } = dialog(confirmArchiveMember(aMember()))
    confirm.onClick()
    expect(onConfirm).not.toHaveBeenCalled()
  })

  it('cannot be closed or answered twice while the save is on its way', () => {
    const { modal, back, confirm, onClose } = dialog(removal, { ...idle, busy: true })
    modal.onClose()
    expect(onClose).not.toHaveBeenCalled()
    expect(modal.open).toBe(true)
    expect(back.disabled).toBe(true)
    expect(confirm.disabled).toBe(true)
  })

  it.each([[STEP_UP_STILL_REFUSED], ['This team member still appears in duties or tasks, so the record must stay.']])('shows inside itself: %s', (error) => {
    const { modal, confirm, note } = dialog(removal, { ...idle, error })
    expect(modal.open).toBe(true)
    expect(note).toBe(error)
    expect(confirm.disabled).toBe(false)
  })

  it('cannot be confirmed again once the record moved on', () => {
    const { confirm, back, note } = dialog(removal, { ...idle, error: MEMBER_WORDS.stale, isOutdated: true })
    expect(note).toBe(MEMBER_WORDS.stale)
    expect(confirm.disabled).toBe(true)
    expect(back.children).toBe('Close')
  })
})

describe('what a person can do to a member', () => {
  const offered = (role: string, member = aMember()) => {
    signInSession({ memberId: 'member-9', name: 'Amani Test', initials: 'AT', role, scope: [{ kind: 'ORGANIZATION' }] })
    const actions = hookOnce(useMemberActions, undefined, (children) => createElement(MemoryRouter, null, children))
    return actions.rowMenu?.(member).map((item) => item.label) ?? []
  }

  it('follows their role', () => {
    expect(offered('System Admin')).toEqual(['Edit', 'Archive', 'Link account'])
    expect(offered('Leadership coordinator')).toEqual(['Edit', 'Archive'])
    expect(offered('Content editor')).toEqual([])
  })

  it('follows the member', () => {
    expect(offered('System Admin', aMember({ has_login: true }))).toEqual(['Edit', 'Archive', 'Unlink account'])
    expect(offered('System Admin', aMember({ archived_at: '2026-01-01T00:00:00Z' }))).toEqual(['Restore', 'Delete'])
  })
})
