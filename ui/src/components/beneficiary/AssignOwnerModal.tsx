import { useState } from 'react'
import { UserCheck } from 'lucide-react'
import { Modal } from '@/components/ui/Modal'
import { caseOwnerChoices } from '@/lib/teamMembers'
import { staffByName } from '@/lib/users'
import { Button } from '@/components/ui/Button'

export interface StaffOption {
  name: string
  role: string
  initials: string
  avatarColor: string
}

const avatarColors = [
  'bg-blue-100 text-blue-700',
  'bg-amber-100 text-amber-700',
  'bg-emerald-100 text-emerald-700',
  'bg-violet-100 text-violet-700',
]

const staffOptionsFor = (currentOwner?: string): StaffOption[] =>
  caseOwnerChoices(currentOwner).map((name, i) => {
    const staff = staffByName(name)
    return {
      name,
      role: staff?.role ?? 'Case Owner',
      initials: staff?.initials ?? name.split(' ').map((part) => part[0]).join(''),
      avatarColor: avatarColors[i % avatarColors.length],
    }
  })

interface Props {
  open: boolean
  currentOwner?: string
  onClose: () => void
  onAssign: (owner: StaffOption) => void
}

export function AssignOwnerModal({ open, currentOwner, onClose, onAssign }: Readonly<Props>) {
  const [selected, setSelected] = useState<string | null>(currentOwner ?? null)
  const staffOptions = open ? staffOptionsFor(currentOwner) : []

  // Re-seed the selection from the latest `currentOwner` whenever the modal closes,
  // so the next open starts from a clean, up-to-date state (no effect needed).
  const handleClose = () => {
    setSelected(currentOwner ?? null)
    onClose()
  }

  return (
    <Modal
      open={open}
      onClose={handleClose}
      title="Assign Owner"
      icon={<UserCheck className="size-5 text-action" />}
      size="sm"
      footer={
        <>
          <Button variant="secondary" onClick={handleClose}>Cancel</Button>
          <Button
            variant="primary"
            disabled={!selected}
            onClick={() => {
              const staff = staffOptions.find((s) => s.name === selected)
              if (staff) onAssign(staff)
            }}
          >
            Assign Owner
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <p className="text-sm text-ink-soft">Choose who is responsible for following up with this student.</p>
        {staffOptions.map((staff) => {
          const isSelected = selected === staff.name
          return (
            <button
              key={staff.name}
              type="button"
              onClick={() => setSelected(staff.name)}
              className={`flex w-full items-center gap-3 rounded-xl border px-3.5 py-3 text-left transition-colors ${
                isSelected ? 'border-action bg-action/5' : 'border-line hover:bg-surface-muted'
              }`}
            >
              <span
                className={`mt-0.5 flex size-4 shrink-0 items-center justify-center rounded-full border-2 ${
                  isSelected ? 'border-action' : 'border-line'
                }`}
              >
                {isSelected && <span className="size-2 rounded-full bg-action" />}
              </span>
              <span className={`flex size-9 shrink-0 items-center justify-center rounded-full text-sm font-bold ${staff.avatarColor}`}>
                {staff.initials}
              </span>
              <div>
                <p className="font-semibold text-ink">{staff.name}</p>
                <p className="text-sm text-ink-soft">{staff.role}</p>
              </div>
            </button>
          )
        })}
      </div>
    </Modal>
  )
}
