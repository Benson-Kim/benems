import { useState, type ReactNode } from 'react'
import { Header } from './Header'
import { SectionTabs } from './SectionTabs'
import { Sidebar } from './Sidebar'
import { TooltipLayer } from '@/components/ui/Tooltip'
import { UndoToastLayer } from '@/components/ui/UndoToast'

export function Shell({ children }: { children: ReactNode }) {
  const [sidebarOpen, setSidebarOpen] = useState(false)

  return (
    // The shell fills the window exactly and only <main> scrolls. Every box is positioned, so
    // absolutely placed children (such as sr-only labels) stay inside it instead of growing the page.
    <div className="relative flex h-dvh overflow-hidden bg-surface-muted">
      <Sidebar open={sidebarOpen} onClose={() => setSidebarOpen(false)} />
      <div className="relative flex min-w-0 flex-1 flex-col">
        <Header onMenuClick={() => setSidebarOpen(true)} />
        <main className="relative flex-1 overflow-y-auto p-4 sm:p-6">
          <SectionTabs />
          {children}
        </main>
      </div>
      <TooltipLayer />
      <UndoToastLayer />
    </div>
  )
}
