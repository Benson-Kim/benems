import { apiBaseUrl } from '@/lib/apiMode'
import { createTransport, segment } from '@/lib/records/transport'
import type { ChangeOptions, WriteOptions } from '@/lib/records/types'
import type { ServerSchool } from './serverSchools'

export type SchoolDetails = Pick<ServerSchool, 'name' | 'category' | 'county' | 'school_type'>
/** The code is given once and never changes. */
export type NewSchool = SchoolDetails & Pick<ServerSchool, 'code'>

export function createSchoolsApi(baseUrl: string) {
  const { create, change } = createTransport(baseUrl)
  const school = (id: string) => `/schools/${segment(id)}`
  return {
    add: (input: NewSchool, options: WriteOptions) => create<ServerSchool>('/schools', input, options),
    update: (id: string, changes: Partial<SchoolDetails>, options: ChangeOptions) => change<ServerSchool>('PATCH', school(id), changes, options),
    archive: (id: string, reason: string, options: ChangeOptions) => change<ServerSchool>('POST', `${school(id)}/archive`, { reason }, options),
    restore: (id: string, options: ChangeOptions) => change<ServerSchool>('POST', `${school(id)}/restore`, {}, options),
  }
}

export const schoolsApi = createSchoolsApi(apiBaseUrl)
