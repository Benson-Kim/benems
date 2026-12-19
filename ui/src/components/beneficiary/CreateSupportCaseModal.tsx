import { useState } from 'react'
import {
  LifeBuoy,
  GraduationCap,
  Banknote,
  HeartHandshake,
  Brain,
  PhoneOff,
  School,
  Check,
  type LucideIcon,
} from 'lucide-react'
import { Modal } from '@/components/ui/Modal'
import { labelClass } from '@/lib/formStyles'
import { Button } from '@/components/ui/Button'
import { TextArea } from '@/components/ui/TextArea'

interface CaseType {
  key: string
  icon: LucideIcon
}

const caseTypes: CaseType[] = [
  { key: 'Academic', icon: GraduationCap },
  { key: 'Financial', icon: Banknote },
  { key: 'Welfare', icon: HeartHandshake },
  { key: 'PSS', icon: Brain },
  { key: 'Missing Contact', icon: PhoneOff },
  { key: 'School Issue', icon: School },
]

interface Props {
  open: boolean
  onClose: () => void
  onCreate: (caseType: string, description: string) => void
}

export function CreateSupportCaseModal({ open, onClose, onCreate }: Readonly<Props>) {
  const [caseType, setCaseType] = useState<string | null>(null)
  const [description, setDescription] = useState('')

  // Clear the draft whenever the modal is dismissed, by way of either path,
  // so it always opens fresh next time (no effect needed).
  const reset = () => {
    setCaseType(null)
    setDescription('')
  }

  const handleClose = () => {
    reset()
    onClose()
  }

  return (
    <Modal
      open={open}
      onClose={handleClose}
      title="Create Support Case"
      icon={<LifeBuoy className="size-5 text-action" />}
      footer={
        <>
          <Button variant="secondary" onClick={handleClose}>Cancel</Button>
          <Button
            variant="primary"
            disabled={!caseType}
            onClick={() => {
              if (!caseType) return
              onCreate(caseType, description)
              reset()
            }}
          >
            Create Support Case
          </Button>
        </>
      }
    >
      <div className="space-y-5">
        <p className="text-sm text-ink-soft">
          Flag this student for follow-up by routing it as a tracked support case.
        </p>

        <div className="space-y-1.5">
          <label className={labelClass}>
            Case Type <span className="text-brand-red">*</span>
          </label>
          <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3">
            {caseTypes.map((c) => {
              const selected = caseType === c.key
              return (
                <button
                  key={c.key}
                  type="button"
                  onClick={() => setCaseType(c.key)}
                  className={`relative flex flex-col items-center gap-2 rounded-xl border px-3 py-3.5 text-center transition-colors ${
                    selected ? 'border-action bg-action/5' : 'border-line hover:bg-surface-muted'
                  }`}
                >
                  <span
                    className={`flex size-9 items-center justify-center rounded-lg ${
                      selected ? 'bg-action text-white' : 'bg-action/10 text-action'
                    }`}
                  >
                    <c.icon className="size-[18px]" />
                  </span>
                  <span className="text-xs font-medium text-ink">{c.key}</span>
                  {selected && (
                    <span className="absolute right-1.5 top-1.5 flex size-4 items-center justify-center rounded-full bg-action text-white">
                      <Check className="size-2.5" />
                    </span>
                  )}
                </button>
              )
            })}
          </div>
        </div>

        <div className="space-y-1.5">
          <label className={labelClass}>Description (Optional)</label>
          <TextArea
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="Briefly describe the issue..."
            rows={3}
          />
        </div>
      </div>
    </Modal>
  )
}
