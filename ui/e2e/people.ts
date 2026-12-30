import { readFileSync } from 'node:fs'
import { expect, type Browser, type CDPSession, type Page } from '@playwright/test'
import { PAGE_ORIGIN, PEOPLE_FILE } from './places'

interface Someone {
  password: string
  session: string
}

export const people = () => JSON.parse(readFileSync(PEOPLE_FILE, 'utf8')) as Record<'writer' | 'reader' | 'newcomer' | 'custodian' | 'caller' | 'listener' | 'author' | 'graduate' | 'gatekeeper' | 'finder' | 'doorkeeper' | 'arranger' | 'drafter', Someone>

interface Passkeys {
  tools: CDPSession
  authenticatorId: string
}

export interface PersonsBrowser {
  page: Page
  /** What the page's policy refused, and what the page threw. */
  troubles: string[]
  passkeys: Passkeys
}

/** A browser of somebody who is signed in. Their first one registers a passkey; another has the same one, as if it was synced. */
export async function browserOf(browser: Browser, someone: Someone, synced?: Passkeys): Promise<PersonsBrowser> {
  const context = await browser.newContext()
  // Only a secure address may set such a cookie. The browser counts this computer as one when it sends it
  await context.addCookies([{ name: '__Host-kh_session', value: someone.session, url: PAGE_ORIGIN.replace('http:', 'https:'), httpOnly: true, secure: true, sameSite: 'Lax' }])
  const page = await context.newPage()
  const passkeys = await passkeysFor(page)
  const troubles: string[] = []
  page.on('pageerror', (error) => troubles.push(error.message))
  page.on('console', (message) => {
    if (/Content Security Policy|TrustedScript/i.test(message.text())) troubles.push(message.text())
  })
  // Asked for before anything sensitive, unless it was answered in the last minutes
  const check = page.getByRole('dialog', { name: 'Confirm it is you' }).getByRole('button', { name: 'Use a passkey' })
  await page.addLocatorHandler(check, () => check.click())
  if (synced) {
    const { credentials } = await synced.tools.send('WebAuthn.getCredentials', { authenticatorId: synced.authenticatorId })
    for (const credential of credentials) await passkeys.tools.send('WebAuthn.addCredential', { authenticatorId: passkeys.authenticatorId, credential })
    return { page, troubles, passkeys }
  }
  await page.goto('/mfa/setup')
  await page.getByLabel('Passkey name').fill('Work laptop')
  await page.getByRole('button', { name: 'Register a passkey' }).click()
  const asking = page.getByRole('dialog', { name: 'Confirm it is you' })
  await asking.getByLabel('Password', { exact: true }).fill(someone.password)
  await asking.getByRole('button', { name: 'Confirm' }).click()
  await expect(page.getByText('Passkey saved')).toBeVisible()
  await page.getByLabel(/saved/i).check()
  await page.getByRole('button', { name: /Continue|Done|Finish/ }).click()
  return { page, troubles, passkeys }
}

export async function addBrowser(page: Page, name: string, withPasskey = false): Promise<void> {
  await page.goto('/chat')
  await page.getByLabel('Name for this browser').fill(name)
  if (!withPasskey) await page.getByText('Protect them with my passkey').click()
  await page.getByRole('button', { name: 'Add this browser' }).click()
  await expect(page.getByRole('button', { name: 'New conversation' })).toBeVisible()
}

export async function say(page: Page, text: string): Promise<void> {
  await page.getByLabel('Message', { exact: true }).fill(text)
  await page.getByRole('button', { name: 'Send', exact: true }).click()
  await expect(page.getByRole('list', { name: 'Messages' }).getByText(text)).toBeVisible()
}

/** A passkey that is always held by its owner, and that can keep a secret as a phone's or a laptop's can. */
async function passkeysFor(page: Page): Promise<Passkeys> {
  const tools = await page.context().newCDPSession(page)
  await tools.send('WebAuthn.enable')
  const { authenticatorId } = await tools.send('WebAuthn.addVirtualAuthenticator', {
    options: {
      protocol: 'ctap2',
      ctap2Version: 'ctap2_1',
      transport: 'internal',
      hasResidentKey: true,
      hasUserVerification: true,
      hasPrf: true,
      isUserVerified: true,
      automaticPresenceSimulation: true,
    },
  })
  return { tools, authenticatorId }
}

/** Every search the page sends to this address, as it was typed. */
export function searchesOf(page: Page, path: string): string[] {
  const sent: string[] = []
  page.on('request', (request) => {
    const url = new URL(request.url())
    if (url.pathname.endsWith(path)) sent.push(url.searchParams.get('search') ?? '')
  })
  return sent
}
