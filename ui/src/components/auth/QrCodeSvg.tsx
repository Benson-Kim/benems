import { useMemo } from 'react'
import { encodeQr } from '@/lib/qrCode'

const QUIET_ZONE = 4

/** Draws a QR code locally as SVG, so the encoded secret never leaves this page. */
export function QrCodeSvg({ value, label, size = 192 }: Readonly<{ value: string; label: string; size?: number }>) {
  const qr = useMemo(() => encodeQr(value), [value])
  const extent = qr.size + QUIET_ZONE * 2
  const path = useMemo(() => {
    const parts: string[] = []
    qr.modules.forEach((row, y) =>
      row.forEach((dark, x) => {
        if (dark) parts.push(`M${x + QUIET_ZONE} ${y + QUIET_ZONE}h1v1h-1z`)
      }),
    )
    return parts.join('')
  }, [qr])
  return (
    <svg role="img" aria-label={label} width={size} height={size} viewBox={`0 0 ${extent} ${extent}`} shapeRendering="crispEdges">
      <rect width={extent} height={extent} fill="#ffffff" />
      <path d={path} fill="#000000" />
    </svg>
  )
}
