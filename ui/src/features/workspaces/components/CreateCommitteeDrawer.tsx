import { useState } from 'react'
import { FormDrawer } from '@/components/records/FormDrawer'
import { Field, TextField } from '@/components/records/parts'
import { DateField } from '@/components/ui/DateField'
import { Select } from '@/components/ui/Select'
import { Switch } from '@/components/ui/Toggles'
import { TextArea } from '@/components/ui/TextArea'
import type { Workspace } from '../api/types'
import { useCommitteeMutations } from '../hooks/useWorkspaceMutations'
import { instantOf } from '../model/calendar'
import { MAX_CHARTER, MAX_CODE, MAX_NAME, MAX_SLUG, MIN_QUORUM, slugOf, workspaceProblem } from '../model/validation'
import { GOVERNANCE_KINDS, wordsOf, type GovernanceKind } from '../model/words'

interface Props {
  /** Committees a working group can belong to. */
  parents: readonly Workspace[]
  onClose: () => void
}

export function CreateCommitteeDrawer({ parents, onClose }: Readonly<Props>) {
  const { form, create } = useCommitteeMutations()
  const [name, setName] = useState('')
  const [code, setCode] = useState('')
  const [address, setAddress] = useState<string | null>(null)
  const [kind, setKind] = useState<GovernanceKind>('standing_committee')
  const [parentId, setParentId] = useState('')
  const [until, setUntil] = useState('')
  const [charter, setCharter] = useState('')
  const [quorum, setQuorum] = useState(String(MIN_QUORUM + 1))
  const [needsSecond, setNeedsSecond] = useState(false)
  const [isSafeguarding, setIsSafeguarding] = useState(false)
  const isGroup = kind === 'working_group'
  const slug = address ?? slugOf(name)

  const submit = () => {
    const input = {
      code: code.trim().toUpperCase(),
      slug,
      name: name.trim(),
      governance_kind: kind,
      parent_workspace_id: isGroup ? parentId || null : null,
      charter_summary: charter.trim(),
      quorum_count: Number(quorum) || 0,
      requires_dual_control_finance: kind === 'board' || needsSecond,
      is_safeguarding_compartment: isSafeguarding,
      mandate_valid_until: isGroup ? instantOf(until, '23:59') || null : null,
    }
    const problem = workspaceProblem(input)
    if (problem) return form.refuse(problem)
    create(input, onClose)
  }
  return (
    <FormDrawer
      title="Set up a committee"
      subtitle="Only the people appointed to it see its motions and votes. Setting it up gives you no seat."
      submitLabel="Set up"
      form={form}
      onSubmit={submit}
      onClose={onClose}
    >
      <TextField label="Name" value={name} maxLength={MAX_NAME} onChange={setName} />
      <TextField label="Code" value={code} maxLength={MAX_CODE} onChange={setCode} />
      <TextField label="Address" value={slug} maxLength={MAX_SLUG} onChange={setAddress} />
      <Field label="Kind">
        <Select value={kind} onChange={(value) => setKind(value as GovernanceKind)}>
          {GOVERNANCE_KINDS.map((one) => (
            <option key={one} value={one}>
              {wordsOf(one)}
            </option>
          ))}
        </Select>
      </Field>
      {isGroup && (
        <Field label="Belongs to">
          <Select value={parentId} onChange={setParentId}>
            <option value="">Choose a committee</option>
            {parents.map((one) => (
              <option key={one.id} value={one.id}>
                {one.name}
              </option>
            ))}
          </Select>
        </Field>
      )}
      {isGroup && (
        <Field label="Mandate ends">
          <DateField value={until} onChange={setUntil} />
        </Field>
      )}
      <TextField label="Votes needed to decide" value={quorum} maxLength={2} onChange={setQuorum} />
      <Field label="What it is for">
        <TextArea rows={4} maxLength={MAX_CHARTER} value={charter} onChange={(e) => setCharter(e.target.value)} />
      </Field>
      <Switch
        label="Motions about money need a second person to close them"
        checked={kind === 'board' || needsSecond}
        disabled={kind === 'board'}
        onChange={(e) => setNeedsSecond(e.target.checked)}
      />
      <Switch label="Handles safeguarding cases" checked={isSafeguarding} onChange={(e) => setIsSafeguarding(e.target.checked)} />
      {isSafeguarding && (
        <p className="text-xs text-ink-soft">Only people two custodians cleared can sit on it. It cannot share anything or appear on the school calendar.</p>
      )}
    </FormDrawer>
  )
}
