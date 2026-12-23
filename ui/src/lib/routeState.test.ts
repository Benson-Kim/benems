import { describe, expect, it } from 'vitest'
import { currentLocationTarget, normalizeRoutePathname, readHandedNotice, readStateRecord, readStateString, toSafeInternalPath } from './routeState'

describe('routeState', () => {
  it('reads trimmed non-empty strings and ignores malformed values', () => {
    expect(readStateString({ beneficiaryId: '  BEN-1  ' }, 'beneficiaryId')).toBe('BEN-1')
    expect(readStateString({ beneficiaryId: '   ' }, 'beneficiaryId')).toBeUndefined()
    expect(readStateString({ beneficiaryId: 123 }, 'beneficiaryId')).toBeUndefined()
    expect(readStateString('not-an-object', 'beneficiaryId')).toBeUndefined()
    expect(readStateString(null, 'beneficiaryId')).toBeUndefined()
    expect(readStateString({}, 'toString')).toBeUndefined()
  })

  it('reads records with valid string ids and rejects malformed shapes', () => {
    expect(readStateRecord<{ id: string; name: string }>({ member: { id: 'FM-1', name: 'A' } }, 'member')).toEqual({
      id: 'FM-1',
      name: 'A',
    })
    expect(readStateRecord({ member: { id: '   ' } }, 'member')).toBeNull()
    expect(readStateRecord({ member: { id: 42 } }, 'member')).toBeNull()
    expect(readStateRecord({ member: 'FM-1' }, 'member')).toBeNull()
    expect(readStateRecord([], 'member')).toBeNull()
    expect(readStateRecord({ member: Object.create({ id: 'FM-1' }) }, 'member')).toBeNull()
  })

  it('validates handed notices strictly', () => {
    expect(readHandedNotice({ notice: { tone: 'status', text: 'Saved.' } })).toEqual({
      tone: 'status',
      text: 'Saved.',
    })
    expect(readHandedNotice({ notice: { tone: 'alert', text: 'Failed.' } })).toEqual({
      tone: 'alert',
      text: 'Failed.',
    })
    expect(readHandedNotice({ notice: { tone: 'bogus', text: 'Nope' } })).toBeNull()
    expect(readHandedNotice({ notice: { tone: 'status', text: '   ' } })).toBeNull()
    expect(readHandedNotice({ notice: { tone: 'status', text: 42 } })).toBeNull()
    expect(readHandedNotice('corrupted')).toBeNull()
  })

  it('normalizes percent-encoded, uppercase, and trailing-slash pathnames safely', () => {
    expect(normalizeRoutePathname('/BENEFICIARIES/BEN-1///')).toBe('/beneficiaries/ben-1')
    expect(normalizeRoutePathname('/family/member/%65dit')).toBe('/family/member/edit')
    expect(normalizeRoutePathname('/%6Cogin')).toBe('/login')
    expect(normalizeRoutePathname('/invite/a%2Fb')).toBe('/invite/a%2fb')
    expect(normalizeRoutePathname('/bad/%ZZ/path')).toBe('/bad/%zz/path')
    expect(normalizeRoutePathname('///')).toBe('/')
  })

  it('accepts safe internal paths and rejects external, protocol-relative, or control-char targets', () => {
    expect(toSafeInternalPath('/events/EV-1?tab=overview')).toBe('/events/EV-1?tab=overview')
    expect(toSafeInternalPath('  /beneficiaries  ')).toBe('/beneficiaries')
    expect(toSafeInternalPath('https://evil.example/phish')).toBeNull()
    expect(toSafeInternalPath('//evil.example/phish')).toBeNull()
    expect(toSafeInternalPath('/\\evil.example/phish')).toBeNull()
    expect(toSafeInternalPath('javascript:alert(1)')).toBeNull()
    expect(toSafeInternalPath('/events\n/evil')).toBeNull()
    expect(toSafeInternalPath('')).toBeNull()
    expect(toSafeInternalPath(null)).toBeNull()
  })

  it('collapses repeated leading slashes in currentLocationTarget so protocol-relative paths stay same-origin', () => {
    expect(currentLocationTarget({ pathname: '//beneficiaries', search: '?page=2', hash: '#top' })).toEqual({
      pathname: '/beneficiaries',
      search: '?page=2',
      hash: '#top',
    })
    expect(currentLocationTarget({ pathname: '///', search: '', hash: '' })).toEqual({
      pathname: '/',
      search: '',
      hash: '',
    })
  })
})
