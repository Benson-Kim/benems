import { useQueryClient } from '@tanstack/react-query'
import { useWrite } from '@/components/records/useWrite'
import { wordsFor } from '@/lib/records/failures'
import { schoolsApi, type NewSchool, type SchoolDetails } from './schoolsApi'
import { schoolChoicesKey, type ServerSchool } from './serverSchools'

type Done = () => void

export function useSchoolMutations() {
  const client = useQueryClient()
  const { save, ...form } = useWrite('Change a school')
  const common = {
    words: wordsFor('school'),
    // Students, visits and committees all show the names of schools
    settle: () => client.invalidateQueries(),
    onStale: () => void client.invalidateQueries({ queryKey: schoolChoicesKey }),
  }
  return {
    form,
    add: (input: NewSchool, onSaved: Done) =>
      save({ ...common, intent: ['add', input], send: (key) => schoolsApi.add(input, { key }), fallback: 'The school could not be added. Try again.' }, onSaved),
    update: (id: string, version: number, changes: Partial<SchoolDetails>, onSaved: Done) =>
      save(
        { ...common, intent: ['update', id, version, changes], send: (key) => schoolsApi.update(id, changes, { key, version }), fallback: 'The school could not be changed. Try again.' },
        onSaved,
      ),
    archive: ({ id, version }: ServerSchool, reason: string, onSaved: Done) =>
      save(
        { ...common, intent: ['archive', id, version, reason], send: (key) => schoolsApi.archive(id, reason, { key, version }), fallback: 'The school could not be archived. Try again.' },
        onSaved,
      ),
    restore: ({ id, version }: ServerSchool, onSaved: Done) =>
      save(
        { ...common, intent: ['restore', id, version], send: (key) => schoolsApi.restore(id, { key, version }), fallback: 'The school could not be restored. Try again.' },
        onSaved,
      ),
  }
}
