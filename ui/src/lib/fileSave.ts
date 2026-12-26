import { UserFacingError } from './errors'
import { registerSessionTeardown } from './sessionTeardown'

/** The only content types the app ever hands to the browser as a download. */
export const downloadMimeAllowlist: ReadonlySet<string> = new Set([
  'application/pdf',
  'text/csv;charset=utf-8',
  'application/json',
  'application/zip',
  'text/plain;charset=utf-8',
  'image/jpeg',
  'image/png',
  'image/webp',
])

const reservedWindowsName = /^(con|prn|aux|nul|com[0-9]|lpt[0-9])(\..*)?$/i

const maxNameLength = 150

const trimEdges = (name: string) => name.replace(/^[\s.]+|[\s.]+$/g, '')

/** Cuts the base name by code point so the extension survives and no emoji is split in half. */
function shorten(name: string): string {
  const chars = Array.from(name)
  if (chars.length <= maxNameLength) return name
  const ext = /\.[^.\s]{1,10}$/u.exec(name)?.[0] ?? ''
  const base = Array.from(name.slice(0, name.length - ext.length))
  return `${trimEdges(base.slice(0, maxNameLength - Array.from(ext).length).join(''))}${ext}`
}

/**
 * A file name safe to offer as a download: bidirectional controls (which can make an executable
 * read as a PDF), control characters, path separators and characters reserved by common file
 * systems are removed, and a long name is shortened to 150 characters, keeping its extension.
 */
export function safeFileName(name: string, fallback = 'download'): string {
  const cleaned = shorten(
    trimEdges(
      name
        .normalize('NFC')
        // eslint-disable-next-line no-control-regex -- control characters are exactly what is being removed
        .replace(/[\u0000-\u001f\u007f-\u009f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069\uFEFF]/g, '')
        .replace(/[/\\<>:"|?*]/g, '-'),
    ),
  )
  if (!cleaned) return fallback
  return reservedWindowsName.test(cleaned) ? `_${cleaned}` : cleaned
}

export const REVOKE_AFTER_MS = 10_000

const liveUrls = new Set<string>()

function revoke(url: string) {
  if (liveUrls.delete(url)) URL.revokeObjectURL(url)
}

registerSessionTeardown('download-object-urls', () => {
  for (const url of [...liveUrls]) revoke(url)
})

/** Object URLs not yet revoked; exported for tests. */
export const pendingDownloadUrls = (): number => liveUrls.size

/** Hands a blob to the browser as a download, refusing any content type outside the allowlist. */
export function triggerDownload(fileName: string, blob: Blob): void {
  if (!downloadMimeAllowlist.has(blob.type.toLowerCase())) {
    throw new UserFacingError('This file type cannot be downloaded.')
  }
  const url = URL.createObjectURL(blob)
  liveUrls.add(url)
  const link = document.createElement('a')
  try {
    link.href = url
    link.download = safeFileName(fileName)
    link.rel = 'noopener'
    link.style.display = 'none'
    document.body.appendChild(link)
    link.click()
  } finally {
    link.remove()
    // Some browsers start reading the blob only after the click returns, so it stays alive a while;
    // signing out revokes whatever is still outstanding
    setTimeout(() => revoke(url), REVOKE_AFTER_MS)
  }
}
