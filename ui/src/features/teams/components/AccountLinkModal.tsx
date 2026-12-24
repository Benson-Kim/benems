import { useId, useState, type SubmitEvent } from 'react'
import { Button } from '@/components/ui/Button'
import { Modal } from '@/components/ui/Modal'
import { inputClass } from '@/lib/formStyles'
import type { TeamMember } from '../api/types'
import { useTeamMemberMutations } from '../hooks/useTeamMemberMutations'
import { accountIdProblem, MAX_ACCOUNT_ID } from '../model/validation'
import { confirmLinkAccount } from '../model/viewModels'
import { ConfirmActionDialog } from './ConfirmActionDialog'
import { ErrorNote, Field } from './parts'

interface Props {
  member: TeamMember
  onClose: () => void
  onLinked: (saved: TeamMember) => void
}

export function AccountLinkModal({ member, onClose, onLinked }: Readonly<Props>) {
  const formId = useId()
  const { form, linkAccount } = useTeamMemberMutations()
  const [accountId, setAccountId] = useState('')
  const [problem, setProblem] = useState<string | null>(null)
  const [isAsking, setIsAsking] = useState(false)
  const userId = accountId.trim()

  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault()
    const wrong = accountIdProblem(userId)
    setProblem(wrong)
    if (wrong) return
    form.clear()
    setIsAsking(true)
  }

  return (
    <>
      <Modal
        open
        onClose={() => !form.busy && onClose()}
        title={`Link an account to ${member.name}`}
        footer={
          <>
            <Button onClick={onClose}>Cancel</Button>
            <Button type="submit" form={formId} variant="primary">
              Continue
            </Button>
          </>
        }
      >
        <form id={formId} noValidate onSubmit={submit} className="space-y-3">
          <p className="text-sm text-ink">
            A linked account sees the tasks given to {member.name} and can move them on. It gains no other access: roles are still given under Users &amp; Roles.
          </p>
          <Field label="Account id">
            <input
              className={inputClass}
              value={accountId}
              maxLength={MAX_ACCOUNT_ID}
              autoComplete="off"
              spellCheck={false}
              onChange={(e) => setAccountId(e.target.value)}
            />
          </Field>
          <ErrorNote message={problem} />
        </form>
      </Modal>
      <ConfirmActionDialog
        asking={isAsking ? confirmLinkAccount(member, userId) : null}
        form={form}
        onConfirm={() => linkAccount(member, userId, onLinked)}
        onClose={() => (form.isOutdated ? onClose() : setIsAsking(false))}
      />
      {form.modal}
    </>
  )
}
