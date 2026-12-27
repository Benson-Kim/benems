import { readdirSync } from 'node:fs'
import path from 'node:path'
import { expect, test, type Page } from '@playwright/test'

/** The worker as it is built, in a real browser: only there do real frames show whether they still open after they were sealed. */
const ASSETS = path.resolve(import.meta.dirname, '../node_modules/.browser-tests/assets')
const CALL = '3f0c2c5e-8d2a-4c55-9a53-0d6f1f2b7a10'

type Way = 'script' | 'streams'

interface Line {
  /** Gives one side the keys of an epoch. A stranger's are of the same shape and open nothing. */
  giveKeys(side: 'sender' | 'receiver', epoch: number, isStranger?: boolean): Promise<void>
  requireEpoch(epoch: number): void
  /** Only the sender learns of it, and the receiver would show whatever still came. */
  tellSender(message: { kind: 'require'; epoch: number } | { kind: 'silence'; is_silent: boolean }): void
  counts(): Promise<{ framesSent: number; framesShown: number; soundHeard: number }>
  /** Packets that reached the receiver, whether or not it could open them. The browser counts a frame as sent before the worker drops it. */
  arrived(): Promise<number>
}

const wayOf = (way: Way) => (globalThis as unknown as Record<string, Line>)[way]

/** Two real connections in one page, each with a worker of its own, and a moving picture and a tone between them. */
async function openLine(page: Page, way: Way): Promise<void> {
  const worker = readdirSync(ASSETS).find((name) => /^mediaCrypto\.worker-.*\.js$/.test(name))
  if (!worker) throw new Error('The app was built without the worker of calls.')
  await page.route('**/line', (route) => route.fulfill({ contentType: 'text/html', body: '<!doctype html><title>Line</title><button>Start</button>' }))
  await page.goto('/line')
  // A page plays sound only after somebody clicked in it
  await page.getByRole('button', { name: 'Start' }).click()
  await page.evaluate(
    async ({ address, call, way }) => {
      const places = [0, 1].map((leaf_index) => ({ leaf_index, user_id: `user-${leaf_index}`, device_id: `device-${leaf_index}` }))
      const isStreams = way === 'streams'

      const startSide = async (own_leaf: number) => {
        const worker = new Worker(address, { type: 'module' })
        const { port1, port2 } = new MessageChannel()
        const said: { kind: string; epoch?: number }[] = []
        worker.onmessage = ({ data }) => said.push(data)
        const heard = async (isIt: (message: { kind: string; epoch?: number }) => boolean) => {
          for (let tries = 0; !said.some(isIt); tries += 1) {
            if (tries > 200) throw new Error('The worker did not answer.')
            await new Promise((resolve) => setTimeout(resolve, 25))
          }
        }
        worker.postMessage({ kind: 'open', call_session_id: call }, [port2])
        worker.postMessage({ kind: 'begin', rejoin_seq: 0 })
        await heard(({ kind }) => kind === 'begun')
        const connection = new RTCPeerConnection({ encodedInsertableStreams: isStreams } as RTCConfiguration)
        const lead = (leg: RTCRtpSender | RTCRtpReceiver, id: number, direction: string, media: string) => {
          const pipe = { id, direction, media }
          if (isStreams) {
            const { readable, writable } = (leg as unknown as { createEncodedStreams(): { readable: ReadableStream; writable: WritableStream } }).createEncodedStreams()
            worker.postMessage({ kind: 'pipe', pipe, readable, writable }, [readable, writable] as unknown as Transferable[])
          } else leg.transform = new RTCRtpScriptTransform(worker, pipe)
          if (direction === 'receive') worker.postMessage({ kind: 'point', id, identity: 'user-0:device-0' })
        }
        const giveKeys = async (epoch: number, isStranger: boolean) => {
          const raw = new Uint8Array(await crypto.subtle.digest('SHA-256', Uint8Array.of(epoch, Number(isStranger))))
          const key = await crypto.subtle.importKey('raw', raw, 'HKDF', false, ['deriveKey', 'deriveBits'])
          port1.postMessage({ kind: 'call_key', room_id: 'room', call_session_id: call, rejoin_seq: 0, epoch, own_leaf, members: places, key, sas: new Uint8Array(6) })
          await heard((message) => message.kind === 'standing' && message.epoch === epoch)
        }
        return { worker, connection, lead, giveKeys }
      }

      const [sender, receiver] = await Promise.all([startSide(0), startSide(1)])
      sender.connection.onicecandidate = ({ candidate }) => void receiver.connection.addIceCandidate(candidate ?? undefined)
      receiver.connection.onicecandidate = ({ candidate }) => void sender.connection.addIceCandidate(candidate ?? undefined)
      receiver.connection.ontrack = ({ track, receiver: leg }) => {
        receiver.lead(leg, track.kind === 'audio' ? 1 : 2, 'receive', track.kind)
        const element = document.createElement(track.kind === 'audio' ? 'audio' : 'video')
        element.srcObject = new MediaStream([track])
        element.muted = track.kind === 'video'
        document.body.append(element)
        void element.play()
      }

      const canvas = document.createElement('canvas')
      const drawing = canvas.getContext('2d')
      setInterval(() => {
        if (!drawing) return
        drawing.fillStyle = `hsl(${Math.random() * 360} 80% 50%)`
        drawing.fillRect(Math.random() * 200, Math.random() * 100, 80, 50)
      }, 60)
      const speaker = new AudioContext()
      await speaker.resume()
      const tone = speaker.createOscillator()
      const spoken = speaker.createMediaStreamDestination()
      tone.connect(spoken)
      tone.start()

      const codecs = { audio: 'audio/opus', video: 'video/VP8' }
      for (const track of [spoken.stream.getAudioTracks()[0], canvas.captureStream(15).getVideoTracks()[0]]) {
        const kind = track.kind as 'audio' | 'video'
        const transceiver = sender.connection.addTransceiver(track, { direction: 'sendonly' })
        transceiver.setCodecPreferences((RTCRtpSender.getCapabilities(kind)?.codecs ?? []).filter(({ mimeType }) => mimeType === codecs[kind]))
        sender.lead(transceiver.sender, kind === 'audio' ? 1 : 2, 'send', kind)
      }
      await sender.connection.setLocalDescription()
      await receiver.connection.setRemoteDescription(sender.connection.localDescription ?? { type: 'offer' })
      await receiver.connection.setLocalDescription()
      await sender.connection.setRemoteDescription(receiver.connection.localDescription ?? { type: 'answer' })

      const line: Line = {
        giveKeys: (side, epoch, isStranger = false) => (side === 'sender' ? sender : receiver).giveKeys(epoch, isStranger),
        requireEpoch: (epoch) => {
          for (const { worker } of [sender, receiver]) worker.postMessage({ kind: 'require', epoch })
        },
        tellSender: (message) => sender.worker.postMessage(message),
        counts: async () => {
          const counted = { framesSent: 0, framesShown: 0, soundHeard: 0 }
          for (const report of (await sender.connection.getStats()).values()) if (report.type === 'outbound-rtp' && report.kind === 'video') counted.framesSent = report.framesSent ?? 0
          for (const report of (await receiver.connection.getStats()).values()) {
            if (report.type !== 'inbound-rtp') continue
            if (report.kind === 'video') counted.framesShown = report.framesDecoded ?? 0
            else counted.soundHeard = report.totalAudioEnergy ?? 0
          }
          return counted
        },
        arrived: async () => {
          let packets = 0
          for (const report of (await receiver.connection.getStats()).values()) if (report.type === 'inbound-rtp') packets += report.packetsReceived ?? 0
          return packets
        },
      }
      Object.assign(globalThis, { [way]: line })
    },
    { address: `/assets/${worker}`, call: CALL, way },
  )
}

/** The number stored for the call before anything was sent. Frames are counted from it, so it must never come twice. */
const storedStart = (page: Page) =>
  page.evaluate(
    (call) =>
      new Promise<number>((resolve, reject) => {
        const opening = indexedDB.open('benems-call-starts')
        opening.onerror = () => reject(new Error('The browser store failed.'))
        opening.onsuccess = () => {
          const asking = opening.result.transaction('starts').objectStore('starts').get(call)
          asking.onerror = () => reject(new Error('The browser store failed.'))
          asking.onsuccess = () => resolve((asking.result as { boot: number }).boot)
        }
      }),
    CALL,
  )

test('a page that is loaded again counts its frames from a new number', async ({ page }) => {
  await openLine(page, 'script')
  // Each side has a worker of its own, and both take one
  expect(await storedStart(page)).toBe(2)
  await openLine(page, 'script')
  expect(await storedStart(page)).toBe(4)
})

for (const way of ['script', 'streams'] as const) {
  test.describe(`sealed sound and pictures, led through the worker by way of ${way}`, () => {
    // Sent to the page as words, so everything it uses comes with it
    const line = `(${wayOf.toString()})(${JSON.stringify(way)})`
    const counts = (page: Page) => page.evaluate<Awaited<ReturnType<Line['counts']>>>(`${line}.counts()`)
    const arrived = (page: Page) => page.evaluate<number>(`${line}.arrived()`)
    const giveKeys = (page: Page, side: string, epoch: number, isStranger = false) => page.evaluate(`${line}.giveKeys('${side}', ${epoch}, ${isStranger})`)

    test('arrive whole for somebody with the keys, and stop within half a second when someone is taken out', async ({ page }) => {
      await openLine(page, way)
      expect((await counts(page)).framesShown).toBe(0)
      await giveKeys(page, 'receiver', 1)
      await giveKeys(page, 'sender', 1)
      await expect.poll(async () => (await counts(page)).framesShown).toBeGreaterThan(10)
      await expect.poll(async () => (await counts(page)).soundHeard).toBeGreaterThan(0)

      await page.evaluate(`${line}.requireEpoch(2)`)
      await page.waitForTimeout(500)
      const stopped = await counts(page)
      await page.waitForTimeout(1500)
      expect((await counts(page)).framesShown).toBe(stopped.framesShown)

      await giveKeys(page, 'receiver', 2)
      await giveKeys(page, 'sender', 2)
      await expect.poll(async () => (await counts(page)).framesShown).toBeGreaterThan(stopped.framesShown + 10)
    })

    for (const [reason, stop, resume] of [
      ['someone is taken out', { kind: 'require', epoch: 2 }, () => null],
      ['the call is paused', { kind: 'silence', is_silent: true }, () => ({ kind: 'silence', is_silent: false })],
    ] as const) {
      test(`are no longer sent half a second after ${reason}, though the receiver would show them`, async ({ page }) => {
        await openLine(page, way)
        await giveKeys(page, 'receiver', 1)
        await giveKeys(page, 'sender', 1)
        await expect.poll(async () => (await counts(page)).framesShown).toBeGreaterThan(10)
        await page.evaluate(`${line}.tellSender(${JSON.stringify(stop)})`)
        await page.waitForTimeout(500)
        const stopped = await counts(page)
        const last = await arrived(page)
        await page.waitForTimeout(1500)
        expect(await arrived(page)).toBe(last)
        const release = resume()
        if (!release) return
        await page.evaluate(`${line}.tellSender(${JSON.stringify(release)})`)
        await expect.poll(async () => (await counts(page)).framesShown).toBeGreaterThan(stopped.framesShown + 10)
      })
    }

    test('show nothing to somebody with other keys', async ({ page }) => {
      await openLine(page, way)
      await giveKeys(page, 'receiver', 1, true)
      await giveKeys(page, 'sender', 1)
      await expect.poll(async () => (await counts(page)).framesSent).toBeGreaterThan(20)
      const { framesShown, soundHeard } = await counts(page)
      expect({ framesShown, soundHeard }).toEqual({ framesShown: 0, soundHeard: 0 })
    })
  })
}
