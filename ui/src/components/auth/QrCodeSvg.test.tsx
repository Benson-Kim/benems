import { describe, expect, it } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import { QrCodeSvg } from './QrCodeSvg'

describe('QrCodeSvg', () => {
  it('draws the code as an SVG for a value that fits', () => {
    const html = renderToStaticMarkup(<QrCodeSvg value="otpauth://totp/BeneMS:demo" label="Setup QR" />)
    expect(html).toContain('<svg')
    expect(html).toContain('aria-label="Setup QR"')
  })

  it('shows a short message instead of crashing when the value is too long to encode', () => {
    const html = renderToStaticMarkup(<QrCodeSvg value={'x'.repeat(5000)} label="Setup QR" />)
    expect(html).not.toContain('<svg')
    expect(html).toContain('The QR code could not be drawn')
  })
})
