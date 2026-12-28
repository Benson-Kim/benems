import { useEffect, useId, useRef, type ReactNode } from 'react'
import { Lock, LockOpen, type LucideIcon } from 'lucide-react'
import type { Stream } from '../api/media'

export function Panel({ icon: Icon, title, children }: Readonly<{ icon: LucideIcon; title: string; children: ReactNode }>) {
  const titleId = useId()
  return (
    <section aria-labelledby={titleId} className="mx-auto max-w-xl space-y-4 rounded-xl border border-line bg-surface p-6">
      <h2 id={titleId} className="flex items-center gap-2 text-lg font-semibold text-ink">
        <Icon className="size-5 text-action" aria-hidden="true" />
        {title}
      </h2>
      {children}
    </section>
  )
}

/** What is not urgent is only read out when it appears inside a status region that was there before. */
export function Notice({ children, isUrgent = false }: Readonly<{ children: ReactNode; isUrgent?: boolean }>) {
  return (
    <div role={isUrgent ? 'alert' : undefined} className="rounded-lg bg-warning/10 px-3 py-2 text-sm text-ink">
      {children}
    </div>
  )
}

export function Protection({ isEncrypted }: Readonly<{ isEncrypted: boolean }>) {
  const Icon = isEncrypted ? Lock : LockOpen
  return (
    <p className={`flex items-center gap-1.5 text-xs font-medium ${isEncrypted ? 'text-success' : 'text-warning'}`}>
      <Icon className="size-3.5" aria-hidden="true" />
      {isEncrypted ? 'End-to-end encrypted' : 'Not end-to-end encrypted, recorded'}
    </p>
  )
}

/** Somebody's camera or screen. */
export function Picture({ stream, label }: Readonly<{ stream: Stream; label: string }>) {
  const element = useRef<HTMLVideoElement>(null)
  useEffect(() => (element.current ? stream.attach(element.current) : undefined), [stream])
  const isOwnFace = stream.isLocal && stream.source === 'camera'
  return (
    <video
      ref={element}
      aria-label={label}
      autoPlay
      playsInline
      muted
      className={`size-full ${stream.source === 'screen' ? 'object-contain' : 'object-cover'} ${isOwnFace ? '-scale-x-100' : ''}`}
    />
  )
}

export function Sound({ stream }: Readonly<{ stream: Stream }>) {
  const element = useRef<HTMLAudioElement>(null)
  useEffect(() => (element.current ? stream.attach(element.current) : undefined), [stream])
  return <audio ref={element} autoPlay />
}
