import { useId, useState, type SubmitEvent } from 'react'
import { Button } from '@/components/ui/Button'
import { Modal } from '@/components/ui/Modal'
import { LIMITS } from '../model/enums'
import { linkFrom } from '../model/richText'
import { ErrorNote, TextField } from './parts'

interface Props {
  /** The address now, or empty for a new link. */
  address: string
  onClose: () => void
  onSet: (address: string) => void
  onRemove: () => void
}

export function LinkModal({ address, onClose, onSet, onRemove }: Readonly<Props>) {
  const formId = useId()
  const [typed, setTyped] = useState(address)
  const [error, setError] = useState<string | null>(null)

  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault()
    const meant = linkFrom(typed)
    if (meant) onSet(meant)
    else setError('Give a web address, such as example.org, or an email address.')
  }

  return (
    <Modal
      open
      onClose={onClose}
      title={address ? 'Change the link' : 'Add a link'}
      footer={
        <>
          {address && <Button onClick={onRemove}>Remove link</Button>}
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" form={formId} variant="primary">
            Save link
          </Button>
        </>
      }
    >
      <form id={formId} noValidate onSubmit={submit} className="space-y-4">
        <ErrorNote message={error} />
        <TextField label="Web or email address" value={typed} maxLength={LIMITS.link} placeholder="https://example.org" onChange={setTyped} />
      </form>
    </Modal>
  )
}
