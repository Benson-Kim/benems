import { lazy, Suspense, useEffect, useState, type ReactNode } from 'react'
import { QueryClientProvider } from '@tanstack/react-query'
import { BrowserRouter, Navigate, Routes, Route, useLocation, useNavigate } from 'react-router-dom'
import { isApiMode, registerMfaEnrollmentHandler } from '@/lib/apiClient'
import { hydrateAllStores, type HydrationResult } from '@/lib/mockStore'
import { queryClient } from '@/lib/queryClient'
import { canAccessPage, canAccessSection, rolesForAction, rolesForSection, grantIsLive } from '@/lib/permissions'
import { sessionIdentityKey, useSignedInUser } from '@/lib/session'
import { Shell } from '@/components/layout/Shell'
import { ErrorBoundary } from '@/components/ui/ErrorBoundary'
import { RequireRole } from '@/components/portal/RequireRole'
import { BudgetStepUpPrompt } from '@/components/auth/BudgetStepUpPrompt'
import { BeneficiaryDocuments } from '@/pages/BeneficiaryDocuments'
import { BeneficiariesList } from '@/pages/BeneficiariesList'
import { Graduates } from '@/pages/Graduates'
import { AcademicProgress } from '@/pages/AcademicProgress'
import { Dashboard } from '@/pages/Dashboard'
import { EducationProgress } from '@/pages/EducationProgress'
import { Engagement } from '@/pages/Engagement'
import { Volunteers } from '@/pages/Volunteers'
import { TeamDuties } from '@/pages/TeamDuties'
import { MissionTrips } from '@/pages/MissionTrips'
import { MissionWorkspace } from '@/pages/MissionWorkspace'
import { Events } from '@/pages/Events'
import { AdultConsentGate, MajorityQueuePage } from '@/features/majority-transitions'
import { MergeRequestsPage } from '@/features/record-merges'
import { EventPage, EventsPage, MissionPage, MissionsPage, RetreatDayPage, RetreatSessionPage } from '@/features/missions'
import { DonorOverviewPage, DonorRecordPage, DonorsPage, OwnSponsorshipPage, SponsorshipPoliciesPage } from '@/features/donors'
import { CommitteeRecordPage, CommitteesPage, WorkspacePage } from '@/features/workspaces'
import { EventDetail } from '@/pages/EventDetail'
import { Schools } from '@/pages/Schools'
import { SchoolCommunications } from '@/pages/SchoolCommunications'
import { Reports } from '@/pages/Reports'
import { MetricDefinitions } from '@/pages/MetricDefinitions'
import { ReportLabels } from '@/pages/ReportLabels'
import { PublicProjection } from '@/pages/PublicProjection'
import { Exports } from '@/pages/Exports'
import { RoleDefinitions } from '@/pages/RoleDefinitions'
import { UsersRoles } from '@/pages/UsersRoles'
import { MySurveys } from '@/pages/MySurveys'
import { MyTranscripts } from '@/pages/MyTranscripts'
import { MyMessages } from '@/pages/MyMessages'
import { Settings } from '@/pages/Settings'
import { Messages } from '@/pages/Messages'
import { AccessDenied } from '@/pages/AccessDenied'
import { SECURITY_SETUP_PATH } from '@/lib/routeState'
import { AccessRequestsPage } from '@/pages/AccessRequests'
import { AccessAdminPage } from '@/pages/AccessAdmin'
import { MyAccessRequestsPage } from '@/pages/MyAccessRequests'
import { NotFound } from '@/pages/NotFound'
import { isServerApiMode } from '@/lib/apiMode'
import { DemoFigures } from '@/components/ui/DemoFigures'
import { ServerEducation } from '@/pages/ServerEducation'
import { ServerSchools } from '@/pages/ServerSchools'
import { RoutedBeneficiaryRecords } from '@/components/beneficiary/BeneficiaryRecords'
import { AddFamilyNote } from '@/pages/AddFamilyNote'
import { AddFamilyMemberNote } from '@/pages/AddFamilyMemberNote'
import { AddEditFamilyMember } from '@/pages/AddEditFamilyMember'
import { AcademicRecordDetails } from '@/pages/AcademicRecordDetails'
import { EditAcademicRecord } from '@/pages/EditAcademicRecord'
import { UploadReportCard } from '@/pages/UploadReportCard'
import { AddObservation } from '@/pages/AddObservation'
import {
  ActiveSessionsPage,
  InviteAcceptPage,
  LoginPage,
  MfaRecoveryPage,
  PasswordForgottenPage,
  PasswordResetPage,
  MfaSetupPage,
} from '@/pages/AuthPages'

// Loaded when first opened, so people who never use them do not download them
const FundPools = lazy(() => import('@/pages/FundPools').then((page) => ({ default: page.FundPools })))
const CurrencyExchange = lazy(() => import('@/pages/CurrencyExchange').then((page) => ({ default: page.CurrencyExchange })))
const GeneralLedger = lazy(() => import('@/pages/GeneralLedger').then((page) => ({ default: page.GeneralLedger })))
const Scholarships = lazy(() => import('@/pages/Scholarships').then((page) => ({ default: page.Scholarships })))
const MyApply = lazy(() => import('@/pages/MyApply').then((page) => ({ default: page.MyApply })))
const ChatPage = lazy(() => import('@/features/chat').then((page) => ({ default: page.ChatPage })))
const ChatDevicesPage = lazy(() => import('@/features/chat').then((page) => ({ default: page.ChatDevicesPage })))
const ChatReportsPage = lazy(() => import('@/features/chat').then((page) => ({ default: page.ChatReportsPage })))
const CallPage = lazy(() => import('@/features/calls').then((page) => ({ default: page.CallPage })))
const RoomCalls = lazy(() => import('@/features/calls').then((page) => ({ default: page.RoomCalls })))
const surveys = () => import('@/features/surveys')
const SurveysPage = lazy(() => surveys().then((feature) => ({ default: feature.SurveysPage })))
const SurveyPage = lazy(() => surveys().then((feature) => ({ default: feature.SurveyPage })))
const CampaignPage = lazy(() => surveys().then((feature) => ({ default: feature.CampaignPage })))
const OwnSurveysPage = lazy(() => surveys().then((feature) => ({ default: feature.OwnSurveysPage })))
const OwnSurveyPage = lazy(() => surveys().then((feature) => ({ default: feature.OwnSurveyPage })))
const MyAwards = lazy(() => import('@/pages/MyAwards').then((page) => ({ default: page.MyAwards })))

const BENEFICIARY_ROLES = rolesForSection('Beneficiaries')
const EDUCATION_ROLES = rolesForSection('Education')
const EVENT_ROLES = rolesForSection('Events')
const TEAM_ROLES = rolesForSection('Team')
const SCHOOL_ROLES = rolesForSection('Schools')
const REPORT_ROLES = rolesForSection('Reports')
const ADMIN_ROLES = rolesForSection('Users & Roles')
const GRADUATE_ROLES = rolesForSection('My portal')
const SETTINGS_ROLES = rolesForSection('Settings')
const COMMITTEE_ROLES = rolesForSection('Committees')
const ROUTER_BASENAME = import.meta.env.BASE_URL.startsWith('/') ? import.meta.env.BASE_URL : '/'

function Loading({ children }: { children: ReactNode }) {
  return <Suspense fallback={<p role="status" className="text-sm text-ink-soft">Loading…</p>}>{children}</Suspense>
}

function RoleHome() {
  const user = useSignedInUser()
  if (!user.authenticated) return <Navigate to="/login" replace />
  if (!grantIsLive(user.grantExpiresAt)) return <AccessDenied reason="grant-expired" />
  if (isServerApiMode && user.mustEnrollMfa) return <Navigate to={SECURITY_SETUP_PATH} replace />
  if (user.role === 'Graduate') return <Navigate to="/my/surveys" replace />
  if (user.role === 'School representative') return <Navigate to="/schools" replace />
  if (!canAccessSection(user, 'Dashboard') && canAccessPage(user, 'Committees', '/committees')) return <Navigate to="/committees" replace />
  if (canAccessPage(user, 'Donor portal', '/donor')) return <Navigate to="/donor" replace />
  if (user.role === 'Guardian proxy') return <Navigate to="/settings" replace />
  if (!canAccessSection(user, 'Dashboard')) return <AccessDenied />
  return <DemoFigures title="Dashboard"><Dashboard key={sessionIdentityKey(user)} /></DemoFigures>
}

/** A graduate's own page, behind the questions someone answers when they turn 18. */
function PortalRoute({ children }: { children: ReactNode }) {
  return <RequireRole roles={GRADUATE_ROLES}>{isServerApiMode ? <AdultConsentGate>{children}</AdultConsentGate> : children}</RequireRole>
}

/** Open to people with a portal and to staff. Whoever has the questions of turning 18 to answer does that first, as in the portal. */
function ChatRoute({ children }: { children: ReactNode }) {
  return (
    <RequireRole roles={rolesForAction('chat.use')} action="chat.use">
      <AdultConsentGate>
        <Loading>{children}</Loading>
      </AdultConsentGate>
    </RequireRole>
  )
}

function StaffMessagesRoute() {
  const user = useSignedInUser()
  if (!user.authenticated) return <Navigate to="/login" replace state={{ from: '/messages' }} />
  if (!grantIsLive(user.grantExpiresAt)) return <AccessDenied reason="grant-expired" />
  if (isServerApiMode && user.mustEnrollMfa) return <Navigate to={SECURITY_SETUP_PATH} replace />
  if (user.role === 'Graduate') return <Navigate to="/my/messages" replace />
  if (!canAccessPage(user, 'Dashboard', '/messages')) return <AccessDenied />
  return <Messages key={sessionIdentityKey(user)} />
}

function RouteErrorBoundary({ children }: { children: ReactNode }) {
  const { pathname, search, key } = useLocation()
  const user = useSignedInUser()
  return <ErrorBoundary resetKey={`${pathname}${search}:${key}:${sessionIdentityKey(user)}`}>{children}</ErrorBoundary>
}

/**
 * Loads server records only for a signed-in person, and again for each new session. Not while the
 * account must set up a second factor or holds only a lapsed grant: the server refuses every
 * record then, and the person is on the setup or renewal page.
 */
function ApiHydrationGate({ children }: { children: ReactNode }) {
  const user = useSignedInUser()
  if (!isApiMode || !user.authenticated || user.mustEnrollMfa || !grantIsLive(user.grantExpiresAt)) return <>{children}</>
  return <SessionHydration key={sessionIdentityKey(user)}>{children}</SessionHydration>
}

function SessionHydration({ children }: { children: ReactNode }) {
  const [booted, setBooted] = useState(false)
  const [retrying, setRetrying] = useState(false)
  const [result, setResult] = useState<HydrationResult | null>(null)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let cancelled = false
    void hydrateAllStores()
      .then((res) => {
        if (cancelled) return
        setResult(res)
        setBooted(true)
        setRetrying(false)
        void queryClient.invalidateQueries()
      })
      .catch((err) => {
        if (cancelled) return
        setResult({
          ok: false,
          failedKeys: [],
          message: err instanceof Error ? err.message : 'Unable to connect to the API.',
        })
        setBooted(true)
        setRetrying(false)
      })
    return () => {
      cancelled = true
    }
  }, [attempt])

  if (!booted) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-surface-muted p-6 text-sm text-ink-soft" role="status">
        Loading…
      </div>
    )
  }

  return (
    <>
      {result && !result.ok && (
        <div role="alert" className="flex flex-wrap items-center justify-between gap-3 border-b border-danger/30 bg-danger/10 px-4 py-2.5 text-sm text-danger">
          <span>{result.message}</span>
          <button
            type="button"
            disabled={retrying}
            onClick={() => {
              setRetrying(true)
              setAttempt((n) => n + 1)
            }}
            className="rounded-md border border-danger/40 bg-surface px-3 py-1 text-xs font-medium text-danger hover:bg-danger/10 disabled:opacity-60"
          >
            {retrying ? 'Retrying…' : 'Retry'}
          </button>
        </div>
      )}
      {children}
    </>
  )
}

/** Sends the person to two-step setup whenever the server refuses a request until they enrol. */
function MfaEnrollmentRedirect() {
  const navigate = useNavigate()
  useEffect(() => {
    registerMfaEnrollmentHandler(() => void navigate('/mfa/setup', { replace: true }))
    return () => registerMfaEnrollmentHandler(null)
  }, [navigate])
  return null
}

export default function App() {
  return (
    <ErrorBoundary>
      <QueryClientProvider client={queryClient}>
        <BudgetStepUpPrompt />
        <ApiHydrationGate>
          <BrowserRouter basename={ROUTER_BASENAME}>
            <MfaEnrollmentRedirect />
            <Shell>
            <RouteErrorBoundary>
              <Routes>
                <Route path="/login" element={<LoginPage />} />
                <Route path="/invite" element={<InviteAcceptPage />} />
                <Route path="/invite/:token" element={<InviteAcceptPage />} />
                <Route path="/account/password/forgotten" element={<PasswordForgottenPage />} />
                <Route path="/account/password/reset" element={<PasswordResetPage />} />
                <Route path="/account/password/reset/:key" element={<PasswordResetPage />} />
                <Route path="/mfa/setup" element={<RequireRole roles={SETTINGS_ROLES}><MfaSetupPage /></RequireRole>} />
                <Route path="/mfa/recovery" element={<MfaRecoveryPage />} />
                <Route path="/sessions" element={<RequireRole roles={SETTINGS_ROLES}><ActiveSessionsPage /></RequireRole>} />
                <Route path="/access-requests" element={<RequireRole roles={rolesForAction('access.view')} action="access.view"><AccessRequestsPage /></RequireRole>} />
                <Route path="/access" element={<RequireRole roles={rolesForAction('access.roster')} action="access.roster"><AccessAdminPage /></RequireRole>} />
                <Route path="/my-access-requests" element={<RequireRole roles={SETTINGS_ROLES}><MyAccessRequestsPage /></RequireRole>} />
                <Route path="/" element={<RoleHome />} />
                <Route path="/beneficiaries" element={<RequireRole roles={BENEFICIARY_ROLES}><BeneficiariesList /></RequireRole>} />
                <Route path="/beneficiaries/:beneficiaryId" element={<RequireRole roles={BENEFICIARY_ROLES}><BeneficiaryDocuments /></RequireRole>} />
                <Route path="/graduates" element={<RequireRole roles={BENEFICIARY_ROLES}><DemoFigures title="Graduates"><Graduates /></DemoFigures></RequireRole>} />
                <Route path="/academic-progress" element={<RequireRole roles={EDUCATION_ROLES}><DemoFigures title="Academic progress"><AcademicProgress /></DemoFigures></RequireRole>} />
                <Route path="/family/note" element={<RequireRole roles={rolesForAction('beneficiary.note')}><RoutedBeneficiaryRecords part="family"><AddFamilyNote /></RoutedBeneficiaryRecords></RequireRole>} />
                <Route path="/family/member-note" element={<RequireRole roles={rolesForAction('beneficiary.note')}><RoutedBeneficiaryRecords part="family"><AddFamilyMemberNote /></RoutedBeneficiaryRecords></RequireRole>} />
                <Route path="/family/member/new" element={<RequireRole roles={rolesForAction('beneficiary.edit')}><RoutedBeneficiaryRecords part="family"><AddEditFamilyMember /></RoutedBeneficiaryRecords></RequireRole>} />
                <Route path="/family/member/edit" element={<RequireRole roles={rolesForAction('beneficiary.edit')}><RoutedBeneficiaryRecords part="family"><AddEditFamilyMember /></RoutedBeneficiaryRecords></RequireRole>} />
                <Route path="/education" element={<RequireRole roles={EDUCATION_ROLES}>{isServerApiMode ? <ServerEducation /> : <EducationProgress />}</RequireRole>} />
                <Route path="/education/:recordId" element={<RequireRole roles={EDUCATION_ROLES}><RoutedBeneficiaryRecords part="education"><AcademicRecordDetails /></RoutedBeneficiaryRecords></RequireRole>} />
                <Route path="/education/new" element={<RequireRole roles={rolesForAction('beneficiary.edit')}><RoutedBeneficiaryRecords part="education"><EditAcademicRecord /></RoutedBeneficiaryRecords></RequireRole>} />
                <Route path="/education/:recordId/edit" element={<RequireRole roles={rolesForAction('beneficiary.edit')}><RoutedBeneficiaryRecords part="education"><EditAcademicRecord /></RoutedBeneficiaryRecords></RequireRole>} />
                <Route path="/education/:recordId/upload-report-card" element={<RequireRole roles={rolesForAction('education.record')}><RoutedBeneficiaryRecords part="education"><UploadReportCard /></RoutedBeneficiaryRecords></RequireRole>} />
                <Route path="/education/:recordId/observations/new" element={<RequireRole roles={rolesForAction('education.record')}><RoutedBeneficiaryRecords part="education"><AddObservation /></RoutedBeneficiaryRecords></RequireRole>} />
                <Route path="/engagement" element={<RequireRole roles={BENEFICIARY_ROLES}><DemoFigures title="Engagement"><Engagement /></DemoFigures></RequireRole>} />
                <Route path="/volunteers" element={<RequireRole roles={TEAM_ROLES}><Volunteers /></RequireRole>} />
                <Route path="/team" element={<RequireRole roles={TEAM_ROLES}><TeamDuties /></RequireRole>} />
                <Route path="/scholarships" element={<RequireRole roles={rolesForAction('scholarship.view')} action="scholarship.view"><Loading><Scholarships /></Loading></RequireRole>} />
                <Route path="/missions" element={<RequireRole roles={EVENT_ROLES}>{isServerApiMode ? <MissionsPage /> : <MissionTrips />}</RequireRole>} />
                <Route path="/missions/:missionId" element={<RequireRole roles={EVENT_ROLES}>{isServerApiMode ? <MissionPage /> : <MissionWorkspace />}</RequireRole>} />
                <Route path="/events" element={<RequireRole roles={EVENT_ROLES}>{isServerApiMode ? <EventsPage /> : <Events />}</RequireRole>} />
                <Route path="/events/:eventId" element={<RequireRole roles={EVENT_ROLES}>{isServerApiMode ? <EventPage /> : <EventDetail />}</RequireRole>} />
                {isServerApiMode && (
                  <>
                    <Route path="/surveys" element={<RequireRole roles={rolesForAction('survey.view')} action="survey.view"><Loading><SurveysPage /></Loading></RequireRole>} />
                    <Route path="/surveys/campaigns/:campaignId" element={<RequireRole roles={rolesForAction('survey.view')} action="survey.view"><Loading><CampaignPage /></Loading></RequireRole>} />
                    <Route path="/surveys/:instrumentId" element={<RequireRole roles={rolesForAction('survey.view')} action="survey.view"><Loading><SurveyPage /></Loading></RequireRole>} />
                    <Route path="/my/surveys/:surveyId" element={<PortalRoute><Loading><OwnSurveyPage /></Loading></PortalRoute>} />
                    <Route path="/currency-exchange" element={<RequireRole roles={rolesForAction('finance.pool.view')} action="finance.pool.view"><Loading><CurrencyExchange /></Loading></RequireRole>} />
                    <Route path="/ledger" element={<RequireRole roles={rolesForAction('finance.ledger.view')} action="finance.ledger.view"><Loading><GeneralLedger /></Loading></RequireRole>} />
                    <Route path="/retreat-days/:dayId" element={<RequireRole roles={EVENT_ROLES}><RetreatDayPage /></RequireRole>} />
                    <Route path="/retreat-sessions/:sessionId" element={<RequireRole roles={EVENT_ROLES}><RetreatSessionPage /></RequireRole>} />
                    <Route path="/committees" element={<RequireRole roles={COMMITTEE_ROLES}><CommitteesPage /></RequireRole>} />
                    <Route path="/committees/:workspaceId" element={<RequireRole roles={rolesForAction('workspace.view')} action="workspace.view"><CommitteeRecordPage /></RequireRole>} />
                    <Route path="/w/:workspaceSlug/:page?" element={<RequireRole roles={SETTINGS_ROLES}><WorkspacePage /></RequireRole>} />
                    <Route path="/chat/:roomId?" element={<ChatRoute><ChatPage aboveMessages={(room) => <RoomCalls room={room} />} /></ChatRoute>} />
                    <Route path="/calls/:callId" element={<ChatRoute><CallPage /></ChatRoute>} />
                    <Route path="/chat/devices" element={<ChatRoute><ChatDevicesPage /></ChatRoute>} />
                    <Route path="/chat/reports" element={<RequireRole roles={rolesForAction('chat.safeguard')} action="chat.safeguard"><Loading><ChatReportsPage /></Loading></RequireRole>} />
                    <Route path="/merge-requests" element={<RequireRole roles={rolesForAction('beneficiary.edit')} action="beneficiary.edit"><MergeRequestsPage /></RequireRole>} />
                    <Route path="/majority-transitions" element={<RequireRole roles={rolesForAction('majority.view')} action="majority.view"><MajorityQueuePage /></RequireRole>} />
                    <Route path="/donors" element={<RequireRole roles={rolesForAction('donor.view')} action="donor.view"><DonorsPage /></RequireRole>} />
                    <Route path="/donors/:donorId" element={<RequireRole roles={rolesForAction('donor.view')} action="donor.view"><DonorRecordPage /></RequireRole>} />
                    <Route path="/sponsorship-policies" element={<RequireRole roles={rolesForAction('sponsorship.viewPolicy')} action="sponsorship.viewPolicy"><SponsorshipPoliciesPage /></RequireRole>} />
                    <Route path="/donor" element={<RequireRole roles={rolesForAction('donor.viewPortal')} action="donor.viewPortal"><DonorOverviewPage /></RequireRole>} />
                    <Route path="/my/sponsors" element={<RequireRole roles={rolesForAction('portal.sponsorshipConsent')} action="portal.sponsorshipConsent"><AdultConsentGate><OwnSponsorshipPage /></AdultConsentGate></RequireRole>} />
                  </>
                )}
                <Route path="/fund-pools" element={<RequireRole roles={rolesForAction('finance.pool.view')} action="finance.pool.view"><Loading><FundPools /></Loading></RequireRole>} />
                <Route path="/schools" element={<RequireRole roles={SCHOOL_ROLES}>{isServerApiMode ? <ServerSchools /> : <Schools />}</RequireRole>} />
                <Route path="/communications" element={<RequireRole roles={SCHOOL_ROLES}><DemoFigures title="Communications"><SchoolCommunications /></DemoFigures></RequireRole>} />
                <Route path="/reports" element={<RequireRole roles={REPORT_ROLES}><DemoFigures title="Reports"><Reports /></DemoFigures></RequireRole>} />
                <Route path="/metric-definitions" element={<RequireRole roles={REPORT_ROLES}><MetricDefinitions /></RequireRole>} />
                <Route path="/report-labels" element={<RequireRole roles={REPORT_ROLES}><ReportLabels /></RequireRole>} />
                <Route path="/public-projection" element={<RequireRole roles={REPORT_ROLES}><DemoFigures title="Public projection"><PublicProjection /></DemoFigures></RequireRole>} />
                <Route path="/exports" element={<RequireRole roles={rolesForAction('export.request')}><DemoFigures title="Exports"><Exports /></DemoFigures></RequireRole>} />
                <Route path="/users" element={<RequireRole roles={ADMIN_ROLES}><UsersRoles /></RequireRole>} />
                <Route path="/role-definitions" element={<RequireRole roles={ADMIN_ROLES}><RoleDefinitions /></RequireRole>} />
                <Route path="/settings" element={<RequireRole roles={SETTINGS_ROLES}><Settings /></RequireRole>} />
                <Route path="/messages" element={<StaffMessagesRoute />} />
                <Route path="/my/surveys" element={<PortalRoute>{isServerApiMode ? <Loading><OwnSurveysPage /></Loading> : <MySurveys />}</PortalRoute>} />
                <Route path="/my/transcripts" element={<PortalRoute><MyTranscripts /></PortalRoute>} />
                <Route path="/my/apply" element={<PortalRoute><Loading><MyApply /></Loading></PortalRoute>} />
                <Route path="/my/awards" element={<PortalRoute><Loading><MyAwards /></Loading></PortalRoute>} />
                <Route path="/my/messages" element={<PortalRoute><MyMessages /></PortalRoute>} />
                <Route path="/access-denied" element={<AccessDenied />} />
                <Route path="*" element={<NotFound />} />
              </Routes>
            </RouteErrorBoundary>
            </Shell>
          </BrowserRouter>
        </ApiHydrationGate>
      </QueryClientProvider>
    </ErrorBoundary>
  )
}
