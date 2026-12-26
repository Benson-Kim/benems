import { expect, test, type Page } from '@playwright/test'
import { addBrowser, browserOf, people, say, type PersonsBrowser } from './people'

test.describe.configure({ mode: 'serial' })

let writer: Page
let reader: Page
let passkeys: PersonsBrowser['passkeys']
const troubles: string[][] = []

/** Everything this site keeps in the browser: names, values, and whether a key in it can be taken out. */
const kept = (page: Page) =>
  page.evaluate(async () => {
    const done = <T>(request: IDBRequest<T>) =>
      new Promise<T>((resolve, reject) => {
        request.onsuccess = () => resolve(request.result)
        request.onerror = () => reject(request.error ?? new Error('Not read.'))
      })
    const latin = (bytes: Uint8Array) => Array.from(bytes, (byte) => String.fromCharCode(byte)).join('')
    let text = ''
    const keys: { type: string; algorithm: string; extractable: boolean }[] = []
    const look = (value: unknown) => {
      if (value instanceof CryptoKey) keys.push({ type: value.type, algorithm: value.algorithm.name, extractable: value.extractable })
      else if (value instanceof ArrayBuffer) text += latin(new Uint8Array(value))
      else if (ArrayBuffer.isView(value)) text += latin(new Uint8Array(value.buffer, value.byteOffset, value.byteLength))
      else if (typeof value === 'object' && value !== null) Object.values(value).forEach(look)
      else text += String(value)
    }
    const names = (await indexedDB.databases()).map((one) => one.name ?? '')
    for (const name of names) {
      const database = await done(indexedDB.open(name))
      for (const store of database.objectStoreNames) (await done(database.transaction(store).objectStore(store).getAll())).forEach(look)
      database.close()
    }
    return { names, text, keys }
  })

const openFirstRoom = async (page: Page, name: string) => {
  await page.getByRole('navigation', { name: 'Conversations' }).getByRole('link', { name }).click()
}

test.beforeAll(async ({ browser }) => {
  const one = await browserOf(browser, people().writer)
  const two = await browserOf(browser, people().reader)
  writer = one.page
  passkeys = one.passkeys
  reader = two.page
  troubles.push(one.troubles, two.troubles)
})

test.afterAll(async () => {
  await writer?.context().close()
  await reader?.context().close()
})

test('two people write to each other, and each sees the other’s words as they arrive', async () => {
  await addBrowser(reader, 'Reader laptop')
  await addBrowser(writer, 'Writer laptop')
  await writer.getByRole('button', { name: 'New conversation' }).click()
  await writer.getByLabel('Find a person').fill('Juma')
  await writer.getByRole('button', { name: 'Juma Reader' }).click()
  await writer.getByRole('button', { name: 'Start', exact: true }).click()
  await expect(writer).toHaveURL(/\/chat\/[0-9a-f-]{36}$/)
  await say(writer, 'The bus leaves at seven')

  await openFirstRoom(reader, 'Asha Writer')
  await expect(reader.getByText('The bus leaves at seven')).toBeVisible()
  await say(reader, 'We will be ready')
  await expect(writer.getByText('We will be ready')).toBeVisible({ timeout: 5000 })
})

test('both see the same safety number', async () => {
  const numberOf = async (page: Page) => {
    await page.getByRole('button', { name: /^People/ }).click()
    await page.getByRole('button', { name: 'Compare numbers' }).click()
    const dialog = page.getByRole('dialog', { name: /really/ })
    const digits = dialog.locator('p.font-mono')
    await expect(digits).toBeVisible()
    const shown = await digits.innerText()
    await dialog.getByRole('button', { name: 'The numbers match' }).click()
    await expect(dialog).toBeHidden()
    return shown.replace(/\s/g, '')
  }
  const number = await numberOf(writer)
  expect(number).toMatch(/^\d{30,}$/)
  expect(await numberOf(reader)).toBe(number)
})

test('a picture arrives without the place it was taken', async () => {
  const picture = await writer.evaluate(async () => {
    const canvas = new OffscreenCanvas(40, 30)
    canvas.getContext('2d')?.fillRect(0, 0, 20, 30)
    const drawn = new Uint8Array(await (await canvas.convertToBlob({ type: 'image/jpeg' })).arrayBuffer())
    const note = new TextEncoder().encode('Exif\0\0GPSLatitude 1.2921 S')
    return [...drawn.subarray(0, 2), 0xff, 0xe1, 0, note.length + 2, ...note, ...drawn.subarray(2)]
  })
  const buffer = Buffer.from(picture)
  expect(buffer.includes('GPSLatitude')).toBe(true)
  await writer.locator('input[type=file]').setInputFiles({ name: 'yard.jpg', mimeType: 'image/jpeg', buffer })
  await expect(writer.getByText('yard.jpg')).toBeVisible()
  await say(writer, 'Our yard')

  await expect(reader.getByText('Our yard')).toBeVisible()
  // The page's policy lets nobody fetch such an address, so the picture is kept as it gets one
  await reader.evaluate(() => {
    const address = URL.createObjectURL.bind(URL)
    URL.createObjectURL = (source: Blob) => {
      const made = address(source)
      Object.assign(globalThis, { [made]: source })
      return made
    }
  })
  await reader.getByRole('button', { name: 'Open file' }).click()
  const shown = reader.getByRole('img', { name: 'Sent by Asha Writer' })
  await expect(shown).toBeVisible()
  expect(await shown.getAttribute('src')).toMatch(/^blob:/)
  await expect.poll(() => shown.evaluate((image: HTMLImageElement) => image.naturalWidth)).toBe(40)
  const received = Buffer.from(
    await shown.evaluate(async (image: HTMLImageElement) => {
      const source = (globalThis as unknown as Record<string, Blob>)[image.src]
      return [...new Uint8Array(await source.arrayBuffer())]
    }),
  )
  expect(received.subarray(0, 2).toString('hex')).toBe('ffd8')
  expect(received.includes('GPS')).toBe(false)
})

test('the browser keeps no readable word, and no key that can be taken out', async () => {
  const { text, keys } = await kept(reader)
  expect(text.length).toBeGreaterThan(1000)
  for (const word of ['bus leaves', 'We will be ready', 'yard']) expect(text).not.toContain(word)
  expect(keys.length).toBeGreaterThan(0)
  expect(keys.filter((key) => key.type !== 'public' && key.extractable)).toEqual([])
})

test('words are found on the device, after a reload too', async () => {
  await reader.reload()
  await reader.getByLabel('Search messages on this device').fill('leaves')
  await expect(reader.getByRole('link', { name: /The bus leaves at seven/ })).toBeVisible()
  await reader.getByLabel('Search messages on this device').fill('')
})

test('a second tab takes the conversations over, and the first says so', async () => {
  const second = await reader.context().newPage()
  await second.goto('/chat')
  await expect(second.getByText('open in another tab')).toBeVisible()
  await second.getByRole('button', { name: 'Use them here' }).click()
  await expect(second.getByRole('button', { name: 'New conversation' })).toBeVisible()
  await expect(reader.getByText('closed in this tab')).toBeVisible()
  await second.close()
  await reader.reload()
  await expect(reader.getByRole('button', { name: /^People/ })).toBeVisible()
})

test('a reported message reaches a custodian with its proof', async ({ browser }) => {
  await reader.getByRole('listitem').filter({ hasText: 'Our yard' }).getByRole('button', { name: 'Report this message' }).click()
  await reader.getByLabel('Anything to add').fill('This worried me.')
  await reader.getByRole('button', { name: 'Send report' }).click()
  await expect(reader.getByText('Safeguarding staff have your report')).toBeVisible()
  await expect(reader.getByText('cannot be denied')).toBeVisible()
  await reader.getByRole('dialog', { name: 'Report sent' }).getByRole('button', { name: 'Close' }).first().click()

  const custodian = await browserOf(browser, people().custodian)
  await custodian.page.goto('/chat/reports')
  await custodian.page.getByRole('button', { name: /^Open the report/ }).first().click()
  await expect(custodian.page.getByText('Our yard')).toBeVisible()
  await expect(custodian.page.getByText('This worried me.')).toBeVisible()
  await expect(custodian.page.getByText('The message is exactly what was sent')).toBeVisible()
  expect(custodian.troubles).toEqual([])
  await custodian.page.context().close()
})

test('conversations behind a passkey are locked after a reload, and nothing kept opens them', async ({ browser }) => {
  const { page, troubles: own } = await browserOf(browser, people().newcomer)
  await addBrowser(page, 'Newcomer laptop', true)

  await page.goto('/chat/devices')
  await expect(page.getByText('Your conversations are locked')).toBeVisible()
  expect((await kept(page)).keys.map((key) => key.algorithm)).toEqual(['ECDSA'])
  await page.getByRole('button', { name: 'Unlock' }).click()
  await expect(page.getByText('approved with a passkey')).toBeVisible()
  expect(own).toEqual([])
  await page.context().close()
})

test('a backup opens on another browser with its code, and with no other', async ({ browser }) => {
  await writer.goto('/chat/devices')
  await writer.getByRole('button', { name: 'Back up now' }).click()
  await writer.getByRole('button', { name: 'Make a backup' }).click()
  const recovery = writer.getByRole('dialog', { name: 'Your recovery code' })
  await expect(recovery).toBeVisible()
  const code = await recovery.locator('p.font-mono').innerText()
  await writer.getByText('I have kept the code').click()
  await writer.getByRole('button', { name: 'Done' }).click()

  const other = await browserOf(browser, people().writer, passkeys)
  await addBrowser(other.page, 'Writer phone')
  await other.page.goto('/chat/devices')
  await other.page.getByRole('button', { name: 'Restore a backup' }).click()
  await other.page.getByLabel('Recovery code').fill(code.replace(/[0-9A-Z]/, (first) => (first === '2' ? '3' : '2')))
  await other.page.getByRole('button', { name: 'Restore', exact: true }).click()
  await expect(other.page.getByRole('alert')).toBeVisible()
  await other.page.getByLabel('Recovery code').fill(code)
  await other.page.getByRole('button', { name: 'Restore', exact: true }).click()
  await expect(other.page.getByText(/messages were restored/)).toBeVisible()
  await other.page.goto('/chat')
  await openFirstRoom(other.page, 'Juma Reader')
  await expect(other.page.getByText('The bus leaves at seven')).toBeVisible()

  await openFirstRoom(reader, 'Asha Writer')
  await expect(reader.getByText('Asha Writer has a new device')).toBeVisible()
  await other.page.context().close()
})

test('signing out leaves no list of words behind', async () => {
  expect((await kept(reader)).names).toHaveLength(2)
  await reader.getByRole('button', { name: /Juma Reader/ }).first().click()
  await reader.getByRole('menuitem', { name: /Sign out|Log out/ }).click()
  await expect(reader).toHaveURL(/\/login/)
  await expect.poll(async () => (await kept(reader)).names.length).toBe(1)
})

test('nothing on the way was refused by the page’s policy', () => {
  expect(troubles.flat()).toEqual([])
})
