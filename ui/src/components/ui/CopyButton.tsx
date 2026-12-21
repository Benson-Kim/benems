import { useEffect, useRef, useState } from 'react'
import { Check, Copy } from 'lucide-react'
import { IconButton } from './Button'

const hold = 1500 // how long the tick stays before the copy icon returns

const swap = 'absolute inset-0 m-auto transition-[scale,opacity] duration-100 ease-standard'

/** Copies text, and confirms in place: the copy icon morphs into a tick and back. */
export function CopyButton({ text, label, className = '' }: { text: string; label: string; className?: string }) {
  const [copied, setCopied] = useState(false)
  const timer = useRef<number | undefined>(undefined)
  const mounted = useRef(true)

  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
      window.clearTimeout(timer.current)
    }
  }, [])

  const copy = async () => {
    if (!navigator.clipboard) return
    try {
      await navigator.clipboard.writeText(text)
      if (!mounted.current) return
      setCopied(true)
      window.clearTimeout(timer.current)
      timer.current = window.setTimeout(() => {
        if (mounted.current) setCopied(false)
      }, hold)
    } catch {
      // Clipboard blocked: leave the icon as it is, so nothing claims success
    }
  }

  return (
    <IconButton aria-label={label} onClick={copy} className={`relative ${className}`}>
      <Copy className={`${swap} ${copied ? 'scale-50 opacity-0' : 'scale-100 opacity-100'}`} />
      <Check className={`${swap} text-success ${copied ? 'scale-100 opacity-100' : 'scale-50 opacity-0'}`} />
      <span role="status" className="sr-only">
        {copied ? 'Copied' : ''}
      </span>
    </IconButton>
  )
}
