import { useId, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { Modal } from '@/components/ui/Modal'
import { apiBaseUrl, isApiMode, isServerApiMode } from '@/lib/apiClient'
import { formatDate } from '@/lib/dates'
import { resetMockData } from '@/lib/mockStore'
import { can } from '@/lib/permissions'
import { SECURITY_SETUP_PATH } from '@/lib/routeState'
import { useSignedInUser } from '@/lib/session'
import { fetchSettings, type SettingsSection } from '@/lib/settings'
import { Button } from '@/components/ui/Button'

function SectionCard({ section }: { section: SettingsSection }) {
  const headingId = useId()
  return (
    <section aria-labelledby={headingId} className="rounded-xl border border-line bg-surface p-4">
      <h2 id={headingId} className="text-sm font-semibold text-ink">
        {section.title}
      </h2>
      <p className="mt-1 text-xs text-ink-soft">{section.description}</p>
      <dl className="mt-3 divide-y divide-line">
        {section.settings.map((s) => (
          <div key={s.label} className="flex flex-col gap-1 py-2.5 sm:flex-row sm:justify-between sm:gap-6">
            <dt className="text-xs text-ink-soft">{s.label}</dt>
            <dd className="text-xs font-medium text-ink sm:text-right">{s.value}</dd>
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
  const headingId = useId()
  const user = useSignedInUser()
  const queryClient = useQueryClient()
  const [confirming, setConfirming] = useState(false)
  const [done, setDone] = useState(false)
  const reset = () => {
    if (!can(user, 'settings.reset')) return
    resetMockData()
    void queryClient.resetQueries()
    setConfirming(false)
    setDone(true)
  }

  return (
    <section aria-labelledby={headingId} className="rounded-xl border border-line bg-surface p-4">
      <h2 id={headingId} className="text-sm font-semibold text-ink">
        Demo data
      </h2>
      <p className="mt-1 text-xs text-ink-soft">Changes you make are kept in this browser. Reset puts every list back to the sample data.</p>
      <Button variant="danger" className="mt-3" onClick={() => { setDone(false); setConfirming(true) }}>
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

const OWN_PAGES = [
  { to: SECURITY_SETUP_PATH, label: 'Security and sign-in', text: 'Your authenticator app, passkeys and recovery codes.' },
  { to: '/sessions', label: 'Active sessions', text: 'Where you are signed in, and signing out elsewhere.' },
  { to: '/my-access-requests', label: 'My access requests', text: 'What you asked for, and what was decided.' },
]

function OwnSettings() {
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-ink">Settings</h1>
        <p className="text-sm text-ink-soft">Your own sign-in and access. Settings for the whole organization cannot be seen or changed here yet.</p>
      </div>
      <ul className="divide-y divide-line rounded-xl border border-line bg-surface">
        {OWN_PAGES.map(({ to, label, text }) => (
          <li key={to} className="p-4 text-sm">
            <Link to={to} className="font-medium text-action hover:underline">
              {label}
            </Link>
            <p className="text-ink-soft">{text}</p>
          </li>
        ))}
      </ul>
    </div>
  )
}

export function Settings() {
  return isServerApiMode ? <OwnSettings /> : <OrganisationSettings />
}

function OrganisationSettings() {
  const apiHeadingId = useId()
  const user = useSignedInUser()
  const canReset = can(user, 'settings.reset')
  const { data, isPending, isError } = useQuery({ queryKey: ['settings'], queryFn: fetchSettings })

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-ink">Settings</h1>
        <p className="text-sm text-ink-soft">How BeneMS is set up for KenyaHELP. Only Administrators can change these.</p>
      </div>

      {isError ? (
        <p className="text-sm text-danger">Settings could not be loaded. Try again shortly.</p>
      ) : isPending ? (
        <p className="text-sm text-ink-soft">Loading settings…</p>
      ) : (
        data && (
          <div className="grid items-start gap-4 lg:grid-cols-2">
            {data.map((section) => (
              <SectionCard key={section.id} section={section} />
            ))}
          </div>
        )
      )}
      {canReset && (
        isApiMode ? (
          <section aria-labelledby={apiHeadingId} className="rounded-xl border border-line bg-surface p-4">
            <h2 id={apiHeadingId} className="text-sm font-semibold text-ink">
              Connected API
            </h2>
            <p className="text-sm text-ink-soft">
              Records are loaded from and saved to <code className="font-mono text-xs">{apiBaseUrl}</code>. Browser demo reset is disabled while API mode is active.
            </p>
          </section>
        ) : (
          <ResetDemoData />
        )
      )}
    </div>
  )
}
