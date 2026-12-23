import { describe, expect, it } from 'vitest'
import { UserFacingError } from './errors'
import {
  assertPortalGraduateAccess,
  isPortalGraduate,
  noPortalGraduateMessage,
  portalGraduates,
  resolvePortalGraduateId,
  type PortalGraduate,
} from './portal'

const grads: PortalGraduate[] = [
  { id: 'KH-0412', name: 'Grace Wanjiku' },
  { id: 'KH-0430', name: 'Daniel Otieno' },
]

describe('resolvePortalGraduateId', () => {
  it('returns only active own graduate id when preview is disabled', () => {
    expect(resolvePortalGraduateId({ canPreview: false, graduates: grads, ownGraduateId: 'KH-0430', selectedId: 'KH-0412' })).toBe('KH-0430')
    expect(resolvePortalGraduateId({ canPreview: false, graduates: grads, ownGraduateId: ' KH-0430 ', selectedId: 'KH-0412' })).toBe('KH-0430')
    expect(resolvePortalGraduateId({ canPreview: false, graduates: grads, ownGraduateId: 'KH-9999', selectedId: 'KH-0412' })).toBe('')
    expect(resolvePortalGraduateId({ canPreview: false, graduates: grads, ownGraduateId: '', selectedId: 'KH-0412' })).toBe('')
  })

  it('honors valid selectedId when preview is enabled and falls back to own or first graduate', () => {
    expect(resolvePortalGraduateId({ canPreview: true, graduates: grads, ownGraduateId: 'KH-0430', selectedId: 'KH-0412' })).toBe('KH-0412')
    expect(resolvePortalGraduateId({ canPreview: true, graduates: grads, ownGraduateId: 'KH-0430', selectedId: ' KH-0412 ' })).toBe('KH-0412')
    expect(resolvePortalGraduateId({ canPreview: true, graduates: grads, ownGraduateId: 'KH-0430', selectedId: 'KH-ARCHIVED' })).toBe('KH-0430')
    expect(resolvePortalGraduateId({ canPreview: true, graduates: grads, ownGraduateId: '', selectedId: '' })).toBe('KH-0412')
    expect(resolvePortalGraduateId({ canPreview: true, graduates: [], ownGraduateId: 'KH-0430', selectedId: 'KH-0412' })).toBe('')
  })

  it('returns distinct empty-state guidance for staff previewers vs graduate accounts', () => {
    expect(noPortalGraduateMessage(true)).toMatch(/no active graduate profiles/i)
    expect(noPortalGraduateMessage(false)).toMatch(/not linked to a graduate profile/i)
  })

  it('rejects blank graduate ids even when portal preview is enabled', () => {
    expect(() => assertPortalGraduateAccess('')).toThrow(UserFacingError)
    expect(() => assertPortalGraduateAccess('   ')).toThrow(UserFacingError)
  })

  it('trims whitespace in isPortalGraduate and returns unique non-empty portal graduates', () => {
    const list = portalGraduates()
    expect(list.length).toBeGreaterThan(0)
    expect(new Set(list.map((g) => g.id)).size).toBe(list.length)
    expect(list.every((g) => g.id.length > 0 && g.name.length > 0)).toBe(true)
    expect(isPortalGraduate(` ${list[0].id} `)).toBe(true)
    expect(isPortalGraduate('   ')).toBe(false)
  })
})
