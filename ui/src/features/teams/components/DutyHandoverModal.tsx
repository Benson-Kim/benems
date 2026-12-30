import { useId, useState, type SubmitEvent } from 'react'
import { Button } from '@/components/ui/Button'
import { DateField } from '@/components/ui/DateField'
import { Modal } from '@/components/ui/Modal'
import { formatDate, orgTodayIso } from '@/lib/dates'
import type { Duty, HandoverReceipt } from '../api/types'
import { useMemberChoices } from '../hooks/useChoices'
import { useDutyMutations } from '../hooks/useDutyMutations'
import { dutyLabels } from '../model/enums'
import { handoverProblem } from '../model/validation'
import { confirmHandover, placeOf } from '../model/viewModels'
import { ConfirmActionDialog } from './ConfirmActionDialog'
import { ErrorNote, Field, MemberSearch, MemberSelect } from './parts'

interface Props {
  duty: Duty
  onClose: () => void
  onHandedOver: (receipt: HandoverReceipt) => void
}

export function DutyHandoverModal({ duty, onClose, onHandedOver }: Readonly<Props>) {
  const formId = useId()
  const choices = useMemberChoices()
  const { form, handOver } = useDutyMutations()
  const [next, setNext] = useState({ id: '', name: '' })
  const [untilDate, setUntilDate] = useState(duty.until_date ?? '')
  const [problem, setProblem] = useState<string | null>(null)
  const [isAsking, setIsAsking] = useState(false)
  const input = { to_member_id: next.id, until_date: untilDate }

  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault()
    const wrong = handoverProblem(input, duty)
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
        title={`Hand over ${dutyLabels[duty.duty]}`}
        footer={
          <>
            <Button onClick={onClose}>Cancel</Button>
            <Button type="submit" form={formId} variant="primary">
              Continue
            </Button>
          </>
        }
      >
        <form id={formId} noValidate onSubmit={submit} className="space-y-4">
          <p className="text-sm text-ink">
            {duty.member_name} {duty.from_date && duty.from_date > orgTodayIso() ? `holds this duty from ${formatDate(duty.from_date)}` : 'holds this duty now'} ({placeOf(duty)}). The next person starts the day after their last day.
          </p>
          <MemberSearch choices={choices} />
          <MemberSelect
            label="Hand over to"
            choices={choices}
            value={next.id}
            chosenName={next.name}
            exclude={duty.member_id}
            onChange={(id) => setNext({ id, name: choices.members.find((m) => m.id === id)?.name ?? next.name })}
          />
          <Field label={`${duty.member_name}’s last day`}>
            <DateField value={untilDate} onChange={setUntilDate} />
          </Field>
          <ErrorNote message={problem} />
        </form>
      </Modal>
      <ConfirmActionDialog
        asking={isAsking ? confirmHandover(duty, next.name, untilDate) : null}
        form={form}
        onConfirm={() => handOver(duty, input, onHandedOver)}
        onClose={() => (form.isOutdated ? onClose() : setIsAsking(false))}
      />
      {form.modal}
    </>
  )
}
