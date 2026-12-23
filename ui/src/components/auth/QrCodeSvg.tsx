import { useMemo } from 'react'
import { encodeQr, type QrCode } from '@/lib/qrCode'

const QUIET_ZONE = 4

function tryEncode(value: string): QrCode | null {
  try {
    return encodeQr(value)
  } catch {
    return null
  }
}

function modulePath(qr: QrCode): string {
  const parts: string[] = []
  qr.modules.forEach((row, y) =>
    row.forEach((dark, x) => {
      if (dark) parts.push(`M${x + QUIET_ZONE} ${y + QUIET_ZONE}h1v1h-1z`)
    }),
  )
  return parts.join('')
}

/** Draws a QR code locally as SVG, so the encoded secret never leaves this page. */
export function QrCodeSvg({ value, label, size = 192 }: Readonly<{ value: string; label: string; size?: number }>) {
  const qr = useMemo(() => tryEncode(value), [value])
  const path = useMemo(() => (qr ? modulePath(qr) : ''), [qr])
  if (!qr) {
    return (
      <p role="status" className="text-sm text-ink-soft">
        The QR code could not be drawn. Enter the setup key by hand instead.
      </p>
    )
  }
  const extent = qr.size + QUIET_ZONE * 2
  return (
    <svg role="img" aria-label={label} width={size} height={size} viewBox={`0 0 ${extent} ${extent}`} shapeRendering="crispEdges">
      <rect width={extent} height={extent} fill="#ffffff" />
      <path d={path} fill="#000000" />
    </svg>
  )
}
