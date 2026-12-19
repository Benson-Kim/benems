import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Modal } from '@/components/ui/Modal'
import { formatDate } from '@/lib/dates'
import { resetMockData } from '@/lib/mockStore'
import { fetchSettings, type SettingsSection } from '@/lib/settings'
import { Button } from '@/components/ui/Button'

function SectionCard({ section }: { section: SettingsSection }) {
  const headingId = `${section.id}-heading`
  return (
    <section aria-labelledby={headingId} className="rounded-xl border border-line bg-surface p-5">
      <h2 id={headingId} className="text-lg font-semibold text-ink">
        {section.title}
      </h2>
      <p className="text-sm text-ink-soft">{section.description}</p>
      <dl className="mt-3 divide-y divide-line">
        {section.settings.map((s) => (
          <div key={s.label} className="flex flex-col gap-1 py-3 sm:flex-row sm:justify-between sm:gap-6">
            <dt className="text-sm text-ink-soft">{s.label}</dt>
            <dd className="text-sm font-medium text-ink sm:text-right">{s.value}</dd>
          </div>
        ))}
      </dl>
      <p className="mt-2 text-xs text-ink-soft">
        Last changed {formatDate(section.changedOn)} by {section.changedBy}
      </p>
    </section>
  )
}

function ResetDemoData() {
  const queryClient = useQueryClient()
  const [confirming, setConfirming] = useState(false)
  const [done, setDone] = useState(false)
  const reset = () => {
    resetMockData()
    void queryClient.invalidateQueries()
    setConfirming(false)
    setDone(true)
  }

  return (
    <section aria-labelledby="demo-data-heading" className="rounded-xl border border-line bg-surface p-5">
      <h2 id="demo-data-heading" className="text-lg font-semibold text-ink">
        Demo data
      </h2>
      <p className="text-sm text-ink-soft">Changes you make are kept in this browser. Reset puts every list back to the sample data.</p>
      <Button variant="danger" className="mt-3" onClick={() => setConfirming(true)}>
        Reset demo data
      </Button>
      {done && (
        <p role="status" className="mt-2 text-sm text-success">
          Demo data is back to the sample records.
        </p>
      )}
      <Modal
        open={confirming}
        onClose={() => setConfirming(false)}
        title="Reset demo data?"
        size="sm"
        footer={
          <>
            <Button onClick={() => setConfirming(false)}>Cancel</Button>
            <Button variant="danger" onClick={reset}>
              Reset
            </Button>
          </>
        }
      >
        <p className="text-sm text-ink">Every record you added, edited, archived or deleted goes back to the sample data. This cannot be undone.</p>
      </Modal>
    </section>
  )
}

export function Settings() {
  const { data, isError } = useQuery({ queryKey: ['settings'], queryFn: fetchSettings })

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-ink">Settings</h1>
        <p className="text-sm text-ink-soft">How BeneMS is set up for KenyaHELP. Only Administrators can change these.</p>
      </div>

      {isError ? (
        <p className="text-sm text-danger">Settings could not be loaded. Try again shortly.</p>
      ) : (
        data && (
          <div className="grid items-start gap-4 lg:grid-cols-2">
            {data.map((section) => (
              <SectionCard key={section.id} section={section} />
            ))}
          </div>
        )
      )}
      <ResetDemoData />
    </div>
  )
}
