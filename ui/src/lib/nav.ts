import { normalizeRoutePathname } from './routeState'
import {
  CalendarDays,
  ClipboardList,
  LayoutDashboard,
  Users,
  GraduationCap,
  UsersRound,
  School,
  FileBarChart,
  HeartHandshake,
  Landmark,
  MessagesSquare,
  Scale,
  ShieldCheck,
  Settings,
  type LucideIcon,
} from 'lucide-react'

export interface NavPage {
  label: string
  href: string
}

export interface NavSection {
  label: string
  icon: LucideIcon
  pages: readonly NavPage[]
  related?: readonly string[]
}

export const primaryNav: readonly NavSection[] = [
  { label: 'Dashboard', icon: LayoutDashboard, pages: [{ label: 'Dashboard', href: '/' }, { label: 'Messages', href: '/messages' }] },
  {
    label: 'Beneficiaries',
    icon: Users,
    pages: [
      { label: 'Beneficiaries', href: '/beneficiaries' },
      { label: 'Graduates', href: '/graduates' },
      { label: 'Engagement', href: '/engagement' },
      { label: 'New adults', href: '/majority-transitions' },
      { label: 'Merge requests', href: '/merge-requests' },
      { label: 'Surveys', href: '/surveys' },
    ],
    related: ['/family'],
  },
  {
    label: 'Education',
    icon: GraduationCap,
    pages: [
      { label: 'Education', href: '/education' },
      { label: 'Academic progress', href: '/academic-progress' },
      { label: 'Scholarships', href: '/scholarships' },
    ],
  },
  {
    label: 'Events',
    icon: CalendarDays,
    pages: [
      { label: 'Events', href: '/events' },
      { label: 'Mission trips', href: '/missions' },
      { label: 'Fund pools', href: '/fund-pools' },
      { label: 'Currency exchange', href: '/currency-exchange' },
    ],
    related: ['/retreat-days', '/retreat-sessions'],
  },
  { label: 'Finance', icon: Scale, pages: [{ label: 'General ledger', href: '/ledger' }] },
  {
    label: 'Team',
    icon: UsersRound,
    pages: [
      { label: 'Team and duties', href: '/team' },
      { label: 'Volunteers', href: '/volunteers' },
    ],
  },
  {
    label: 'Conversations',
    icon: MessagesSquare,
    pages: [
      { label: 'Conversations', href: '/chat' },
      { label: 'Chat devices', href: '/chat/devices' },
      { label: 'Reported conversations', href: '/chat/reports' },
    ],
    related: ['/calls'],
  },
  { label: 'Committees', icon: Landmark, pages: [{ label: 'Committees', href: '/committees' }], related: ['/w'] },
  {
    label: 'Donors',
    icon: HeartHandshake,
    pages: [
      { label: 'Donors', href: '/donors' },
      { label: 'Sponsorship policies', href: '/sponsorship-policies' },
    ],
  },
  { label: 'Donor portal', icon: HeartHandshake, pages: [{ label: 'Your support', href: '/donor' }] },
  {
    label: 'Schools',
    icon: School,
    pages: [
      { label: 'Schools', href: '/schools' },
      { label: 'Communications', href: '/communications' },
    ],
  },
  {
    label: 'Reports',
    icon: FileBarChart,
    pages: [
      { label: 'Reports', href: '/reports' },
      { label: 'Metric definitions', href: '/metric-definitions' },
      { label: 'Report labels', href: '/report-labels' },
      { label: 'Public projection', href: '/public-projection' },
      { label: 'Exports', href: '/exports' },
    ],
  },
]

export const secondaryNav: readonly NavSection[] = [
  {
    label: 'Users & Roles',
    icon: ShieldCheck,
    pages: [
      { label: 'Users & Roles', href: '/users' },
      { label: 'Role definitions', href: '/role-definitions' },
    ],
  },
  {
    label: 'My portal',
    icon: ClipboardList,
    pages: [
      { label: 'My surveys', href: '/my/surveys' },
      { label: 'My transcripts', href: '/my/transcripts' },
      { label: 'Apply', href: '/my/apply' },
      { label: 'My awards', href: '/my/awards' },
      { label: 'My messages', href: '/my/messages' },
      { label: 'My sponsors', href: '/my/sponsors' },
    ],
  },
  { label: 'Settings', icon: Settings, pages: [{ label: 'Settings', href: '/settings' }] },
]

const allSections = [...primaryNav, ...secondaryNav]

const normalize = normalizeRoutePathname

const isUnder = (path: string, href: string) => path === href || (href !== '/' && path.startsWith(`${href}/`))

export function sectionFor(pathname: string): NavSection | undefined {
  const path = normalize(pathname)
  return allSections.find(
    (section) =>
      section.pages.some((page) => isUnder(path, page.href)) ||
      (section.related ?? []).some((href) => isUnder(path, href)),
  )
}

export function findNavPage(pathname: string): { section: NavSection; page: NavPage } | undefined {
  const path = normalize(pathname)
  for (const section of allSections) {
    const page = section.pages.find((p) => p.href === path)
    if (page) return { section, page }
  }
  return undefined
}

const APP_NAME = 'KenyaHELP'

const AUTH_PAGE_TITLES: Record<string, string> = {
  '/login': 'Sign in',
  '/mfa/recovery': 'Recover account access',
  '/account/password/forgotten': 'Forgotten password',
  '/account/password/reset': 'Choose a new password',
  '/mfa/setup': 'Two-step verification',
  '/sessions': 'Active sessions',
  '/access-requests': 'Access requests',
  '/access': 'Access & roles',
  '/my-access-requests': 'My access requests',
  '/access-denied': 'Access denied',
}

export function pageTitleFor(pathname: string): string {
  const path = normalize(pathname)
  const label =
    AUTH_PAGE_TITLES[path] ??
    (path.startsWith('/invite') ? 'Accept invitation' : undefined) ??
    (path.startsWith('/account/password/reset/') ? 'Choose a new password' : undefined) ??
    (path.startsWith('/calls/') ? 'Call' : undefined) ??
    findNavPage(path)?.page.label ??
    sectionFor(path)?.label
  return label ? `${label} · ${APP_NAME}` : APP_NAME
}
