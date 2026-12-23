import { useEffect, useRef, useState, type ReactNode } from 'react'
import { useLocation } from 'react-router-dom'
import { normalizeRoutePathname } from '@/lib/routeState'
import { Header } from './Header'
import { SectionTabs } from './SectionTabs'
import { Sidebar } from './Sidebar'
import { TooltipLayer } from '@/components/ui/Tooltip'
import { UndoToastLayer } from '@/components/ui/UndoToast'

export function Shell({ children }: { children: ReactNode }) {
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const mainRef = useRef<HTMLElement>(null)
  const { pathname, search } = useLocation()
  const normalizedPath = normalizeRoutePathname(pathname)
  const isPublicAuthRoute =
    normalizedPath === '/login' ||
    normalizedPath === '/mfa/recovery' ||
    /^\/invite\/[^/]+$/.test(normalizedPath)

  const routeUrl = `${pathname}${search}`
  const [prevRouteUrl, setPrevRouteUrl] = useState(routeUrl)
  if (routeUrl !== prevRouteUrl) {
    setPrevRouteUrl(routeUrl)
    setSidebarOpen(false)
  }

  const authScrollRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const scroller = isPublicAuthRoute ? authScrollRef.current : mainRef.current
    scroller?.scrollTo?.({ top: 0 })
  }, [pathname, isPublicAuthRoute])

  if (isPublicAuthRoute) {
    return (
      <div ref={authScrollRef} className="h-dvh overflow-y-auto bg-surface-muted p-4 sm:p-6">
        <main className="mx-auto max-w-2xl">{children}</main>
        <TooltipLayer />
        <UndoToastLayer />
      </div>
    )
  }

  return (
    // The shell fills the window exactly and only <main> scrolls. Every box is positioned, so
    // absolutely placed children (such as sr-only labels) stay inside it instead of growing the page.
    <div className="relative flex h-dvh overflow-hidden bg-surface-muted">
      <Sidebar open={sidebarOpen} onClose={() => setSidebarOpen(false)} />
      <div className="relative flex min-w-0 flex-1 flex-col">
        <Header onMenuClick={() => setSidebarOpen(true)} />
        <main ref={mainRef} className="relative flex-1 overflow-y-auto p-4 sm:p-6">
          <SectionTabs />
          {children}
        </main>
      </div>
      <TooltipLayer />
      <UndoToastLayer />
    </div>
  )
}
