import { useEffect, useRef, useState, type ReactNode } from 'react'
import { useLocation } from 'react-router-dom'
import { pageTitleFor } from '@/lib/nav'
import { isPublicAuthPath } from '@/lib/routeState'
import { useSignedInUser } from '@/lib/session'
import { AccessReplacedNotice } from './AccessSwitcher'
import { Header } from './Header'
import { SectionTabs } from './SectionTabs'
import { Sidebar } from './Sidebar'
import { TooltipLayer } from '@/components/ui/Tooltip'
import { UndoToastLayer } from '@/components/ui/UndoToast'

function SkipLink() {
  return (
    <a
      href="#main-content"
      className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-50 focus:rounded-lg focus:bg-action focus:px-3 focus:py-2 focus:text-sm focus:font-medium focus:text-white"
    >
      Skip to main content
    </a>
  )
}

export function Shell({ children }: { children: ReactNode }) {
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const mainRef = useRef<HTMLElement>(null)
  const { pathname, search } = useLocation()
  const user = useSignedInUser()
  // Before sign-in there is no navigation, search or inbox: nothing that could reveal or fetch records
  const bare = isPublicAuthPath(pathname) || !user.authenticated

  const routeUrl = `${pathname}${search}`
  const [prevRouteUrl, setPrevRouteUrl] = useState(routeUrl)
  if (routeUrl !== prevRouteUrl) {
    setPrevRouteUrl(routeUrl)
    setSidebarOpen(false)
  }

  const authScrollRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const scroller = bare ? authScrollRef.current : mainRef.current
    scroller?.scrollTo?.({ top: 0 })
  }, [pathname, bare])

  useEffect(() => {
    document.title = pageTitleFor(pathname)
  }, [pathname])

  if (bare) {
    return (
      <div ref={authScrollRef} className="h-dvh overflow-y-auto bg-surface-muted p-4 sm:p-6">
        <SkipLink />
        <main id="main-content" tabIndex={-1} className="mx-auto max-w-2xl focus:outline-none">
          {children}
        </main>
        <TooltipLayer />
        <UndoToastLayer />
      </div>
    )
  }

  return (
    // The shell fills the window exactly and only <main> scrolls. Every box is positioned, so
    // absolutely placed children (such as sr-only labels) stay inside it instead of growing the page.
    <div className="relative flex h-dvh overflow-hidden bg-surface-muted">
      <SkipLink />
      <Sidebar open={sidebarOpen} onClose={() => setSidebarOpen(false)} />
      <div className="relative flex min-w-0 flex-1 flex-col">
        <Header onMenuClick={() => setSidebarOpen(true)} />
        <main id="main-content" tabIndex={-1} ref={mainRef} className="relative flex-1 overflow-y-auto p-4 focus:outline-none sm:p-6">
          <AccessReplacedNotice />
          <SectionTabs />
          {children}
        </main>
      </div>
      <TooltipLayer />
      <UndoToastLayer />
    </div>
  )
}
