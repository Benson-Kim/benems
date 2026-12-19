import { useState, type ReactNode } from 'react'
import { Header } from './Header'
import { SectionTabs } from './SectionTabs'
import { Sidebar } from './Sidebar'

export function Shell({ children }: { children: ReactNode }) {
  const [sidebarOpen, setSidebarOpen] = useState(false)

  return (
    <div className="flex h-screen overflow-hidden bg-surface-muted">
      <Sidebar open={sidebarOpen} onClose={() => setSidebarOpen(false)} />
      <div className="flex min-w-0 flex-1 flex-col">
        <Header onMenuClick={() => setSidebarOpen(true)} />
        <main className="flex-1 overflow-y-auto p-4 sm:p-6">
          <SectionTabs />
          {children}
        </main>
      </div>
    </div>
  )
}
