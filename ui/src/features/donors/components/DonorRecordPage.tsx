import { useState } from 'react'
import { useParams } from 'react-router-dom'
import { ConfirmActionDialog } from '@/components/records/ConfirmActionDialog'
import { Card, Fact, SectionHeading } from '@/components/records/layout'
import { Loaded } from '@/components/records/Loaded'
import { PageHeading } from '@/components/records/PageHeading'
import { ErrorNote } from '@/components/records/parts'
import { Button } from '@/components/ui/Button'
import { orgTodayIso } from '@/lib/dates'
import { can } from '@/lib/permissions'
import type { Confirmation } from '@/lib/records/types'
import { useSignedInUser } from '@/lib/session'
import type { Donor, FundedProgramme } from '../api/types'
import { useDonor, useFundedProgrammes } from '../hooks/queries'
import { useDonorMutations, useProgrammeMutations } from '../hooks/useDonorMutations'
import { partnerKindWords } from '../model/words'
import { DonorDrawer } from './DonorDrawer'
import { DonorSnapshotWorkbench } from './DonorSnapshotWorkbench'
import { NamedSponsorshipDrawer } from './NamedSponsorshipDrawer'
import { EndFundingDrawer, FundProgrammeDrawer, MilestoneDrawer } from './ProgrammeDrawers'
import { ProgrammeTracker } from './ProgrammeTracker'
import { AgreedAdults, SponsorshipCards } from './SponsorshipCards'

const CLOSE_DONOR: Confirmation = {
  title: 'Close this donor?',
  consequence: 'Nothing more can be shared with them, and nobody can be given access to their page. The record and its reference stay in the accounts.',
  confirm: 'Close donor',
  permanent: true,
  needsReason: true,
}

function Details({ donor, canManage }: Readonly<{ donor: Donor; canManage: boolean }>) {
  const { form, archive } = useDonorMutations()
  const [open, setOpen] = useState<'edit' | 'close' | 'named' | null>(null)
  const close = () => {
    form.clear()
    setOpen(null)
  }
  return (
    <section className="space-y-4">
      <SectionHeading title="Details">
        {canManage && (
          <div className="flex flex-wrap gap-2">
            <Button size="sm" onClick={() => setOpen('edit')}>
              Change
            </Button>
            <Button size="sm" onClick={() => setOpen('named')}>
              Named sponsorship
            </Button>
            <Button size="sm" onClick={() => setOpen('close')}>
              Close donor
            </Button>
          </div>
        )}
      </SectionHeading>
      <Card>
        <dl className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          <Fact label="Kind">{partnerKindWords[donor.partner_kind]}</Fact>
          <Fact label="Email">{donor.contact_email || 'None'}</Fact>
          <Fact label="Phone">{donor.phone || 'None'}</Fact>
          <Fact label="Country">{donor.country_code || 'None'}</Fact>
          <Fact label="Billing address">{donor.billing_address || 'None'}</Fact>
          <Fact label="Named sponsorship">{donor.allow_named_sponsorship ? 'On, for adults who agree' : 'Off'}</Fact>
          <Fact label="Notes for staff">{donor.notes || 'None'}</Fact>
          {donor.archived_at && <Fact label="Closed because">{donor.archive_reason}</Fact>}
        </dl>
      </Card>
      {open === 'edit' && <DonorDrawer donor={donor} onClose={close} />}
      {open === 'named' && <NamedSponsorshipDrawer donor={donor} onClose={close} />}
      <ConfirmActionDialog asking={open === 'close' ? CLOSE_DONOR : null} form={form} onConfirm={(reason) => archive(donor, reason, close)} onClose={close} />
      {form.modal}
    </section>
  )
}

type ProgrammeStep = { step: 'milestone' | 'end'; programme: FundedProgramme } | { step: 'fund' }

function Programmes({ donorId, canManage }: Readonly<{ donorId: string; canManage: boolean }>) {
  const programmes = useFundedProgrammes(donorId)
  const { form, reach } = useProgrammeMutations(donorId)
  const [open, setOpen] = useState<ProgrammeStep | null>(null)
  const close = () => setOpen(null)
  return (
    <section className="space-y-4">
      <SectionHeading title="What they support">
        {canManage && (
          <Button size="sm" variant="primary" onClick={() => setOpen({ step: 'fund' })}>
            Add a programme
          </Button>
        )}
      </SectionHeading>
      <ErrorNote message={form.error} />
      <Loaded query={programmes} what="What the donor supports">
        {(items) => (
          <>
            {items.length === 0 && <p className="text-sm text-ink-soft">No programme is linked to this donor yet.</p>}
            {items.map((programme) => (
              <ProgrammeTracker
                key={programme.id}
                programme={programme}
                actions={
                  canManage && (
                    <div className="flex flex-wrap gap-2">
                      <Button size="sm" onClick={() => setOpen({ step: 'milestone', programme })}>
                        Add a milestone
                      </Button>
                      <Button size="sm" onClick={() => setOpen({ step: 'end', programme })}>
                        End support
                      </Button>
                    </div>
                  )
                }
                milestoneAction={(milestone) =>
                  canManage &&
                  !milestone.reached_on && (
                    <Button size="sm" disabled={form.busy} aria-label={`Mark ${milestone.title} as reached today`} onClick={() => reach(milestone.id, orgTodayIso())}>
                      Reached today
                    </Button>
                  )
                }
              />
            ))}
          </>
        )}
      </Loaded>
      {open?.step === 'fund' && <FundProgrammeDrawer donorId={donorId} onClose={close} />}
      {open?.step === 'milestone' && <MilestoneDrawer donorId={donorId} programme={open.programme} onClose={close} />}
      {open?.step === 'end' && <EndFundingDrawer donorId={donorId} programme={open.programme} onClose={close} />}
      {form.modal}
    </section>
  )
}

export function DonorRecordPage() {
  const { donorId = '' } = useParams()
  const user = useSignedInUser()
  return (
    <Loaded query={useDonor(donorId)} what="The donor">
      {(donor) => {
        const isOpen = !donor.archived_at
        const canManage = isOpen && can(user, 'donor.manage')
        return (
          <div className="space-y-8">
            <PageHeading title={donor.display_name} back={{ to: '/donors', label: 'Donors' }}>
              {donor.partner_code}
              {!isOpen && ', closed'}
            </PageHeading>
            <Details donor={donor} canManage={canManage} />
            <Programmes donorId={donor.id} canManage={canManage} />
            <DonorSnapshotWorkbench donorId={donor.id} isOpen={isOpen} />
            {donor.allow_named_sponsorship ? <SponsorshipCards donorId={donor.id} /> : isOpen && <AgreedAdults donorId={donor.id} />}
          </div>
        )
      }}
    </Loaded>
  )
}
