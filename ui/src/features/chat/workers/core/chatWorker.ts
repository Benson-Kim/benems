import { makeKeyPackageRef, privateKeyPackageDecoder, privateKeyPackageEncoder, decode, encode } from 'ts-mls'
import { copyOf, fromBase64, fromHex, fromUtf8, join, toBase64, toHex, uint32, uint64, utf8, uuidBytes, type Bytes } from '../../model/bytes'
import type { SentFile } from '../../model/franking'
import type { Answered, Asked, CallKeyMessage, CallKeyRequest, ChatRequests, DeviceState, RequestName } from '../../model/workerProtocol'
import { newRecoveryCode, openBackup, sealBackup } from './backup'
import { conversations, proofOf, shown, type Conversations } from './conversations'
import { openFile, sealFile } from './files'
import { groupsFor, readKeyPackage, readWelcome, writeKeyPackage, type Groups, type Own, type OwnPackage } from './groups'
import { openLogBook, type LogBook } from './logBook'
import { DECRYPTS, paced, type Clock } from './pace'
import { ChatProblem } from './problem'
import { searchIndex, wordsOf, type SearchIndex } from './searchIndex'
import { BrokenSeal, rootFrom, sealed, workingKeys, type SealedShelf } from './sealing'
import type { Shelf } from './shelf'
import { newIdentity, signWith, suiteFor, type Identity } from './suite'
import { messageName, readKept, type KeptMessage } from './timeline'
import { trustIn, type Seen, type Trust } from './trust'

const ENROL_LABEL = utf8('benems-chat-device-enroll-v1')
const VOUCH_LABEL = utf8('benems-chat-device-cross-sign-v1')
const CALL_KEY_LABEL = 'benems-call-sframe-v1'
const CALL_SAS_LABEL = 'benems-call-sas-v1'
const DEVICE = 'device'
/** Opens only under the right secret, so a wrong passkey is noticed before anything is written. */
const CHECK = 'check'
/** Says that every message kept here has its words filed. It goes when the words do. */
const ALL_FILED = 'filed'
const PACKAGE_DAYS = 30
const BACKUP_BYTES = 200_000
const MOST_FOUND = 50

type Protection = { kind: 'passkey'; credential_id: Bytes; salt: Bytes } | { kind: 'browser'; root: CryptoKey; salt: Bytes }

interface StoredDevice {
  user_id: string
  device_id: string
  identity: Identity
  protection: Protection
}

interface Working {
  device: StoredDevice
  own: Own
  shelf: SealedShelf
  search: SealedShelf
  book: LogBook
  groups: Groups
  trust: Trust
  index: SearchIndex
  talk: Conversations
}

export interface Places {
  /** Both belong to one person on this browser. The words are apart, so signing out can delete them whole. */
  open(userId: string): Promise<{ main: Shelf; words: Shelf }>
  /** False when another tab holds this person's device. Two at once would use the same keys twice. */
  hold(userId: string, takeOver: boolean): Promise<boolean>
}

type Handlers = { [N in RequestName]: (input: Asked<N>) => Promise<Answered<N>> }

interface BackupContent {
  head: { sequence: number; hash: string }
  trust: [string, Seen][]
  messages: KeptMessage[]
}

export interface ChatWorker {
  answer<N extends RequestName>(name: N, input: Asked<N>): Promise<Answered<N>>
  bindCallMediaPort(port: MessagePort): void
}

export function chatWorker(places: Places, clock?: Clock): ChatWorker {
  const pace = paced(DECRYPTS.most, DECRYPTS.milliseconds, clock)
  let shelves: { main: Shelf; words: Shelf } | null = null
  let stored: StoredDevice | null = null
  let draft: { device: Omit<StoredDevice, 'protection'>; salt: Bytes } | null = null
  let working: Working | null = null
  let callPort: MessagePort | null = null
  const sealedFiles = new Map<string, Omit<SentFile, 'attachment_id'>>()

  const clear = async (shelf: Shelf) => shelf.write(new Map((await shelf.names('')).map((name) => [name, null])))

  function ready(): Working {
    if (!working) throw new ChatProblem('locked', 'Conversations are locked on this device.')
    return working
  }

  const describe = (): DeviceState => {
    if (!stored) return { kind: 'none' }
    const { device_id, protection } = stored
    if (working) return { kind: 'ready', device_id, public_key: copyOf(stored.identity.publicKey), with_passkey: protection.kind === 'passkey' }
    if (protection.kind === 'browser') throw new Error('A device without a passkey is never locked.')
    return { kind: 'locked', device_id, credential_id: copyOf(protection.credential_id), salt: copyOf(protection.salt) }
  }

  async function begin(device: StoredDevice, root: CryptoKey, isNew: boolean): Promise<void> {
    if (!shelves) throw new Error('Nothing is open.')
    const keys = await workingKeys(root, device.protection.salt)
    const shelf = sealed(shelves.main, keys.masterWrap)
    if (isNew) await shelf.write(new Map([[CHECK, utf8(device.device_id)]]))
    const check = await shelf.read(CHECK).catch((error: unknown) => {
      if (error instanceof BrokenSeal) return null
      throw error
    })
    if (!check || fromUtf8(check) !== device.device_id) throw new ChatProblem('wrong_passkey', 'That passkey does not open the conversations on this device.')
    const search = sealed(shelves.words, keys.masterWrap)
    const own: Own = { userId: device.user_id, deviceId: device.device_id, identity: device.identity }
    const book = await openLogBook(shelf)
    const groups = await groupsFor(own, book)
    const index = searchIndex(search, keys.search)
    const trust = trustIn(shelf, book)
    const talk = conversations({ shelf, groups, book, index, own, trust, pace })
    working = { device, own, shelf, search, book, groups, index, talk, trust }
  }

  // Key packages

  const packageName = (ref: Uint8Array) => `package:${toHex(ref)}`

  async function filePackage({ publicPackage, privatePackage }: OwnPackage, isLastResort: boolean): Promise<{ name: string; bytes: Bytes; wire: string }> {
    const { own } = ready()
    const wire = writeKeyPackage(publicPackage)
    const ref = await makeKeyPackageRef(publicPackage, (await suiteFor(own.identity)).hash)
    const until = uint64(Date.now() + PACKAGE_DAYS * 86_400_000)
    const bytes = join(Uint8Array.of(isLastResort ? 1 : 0), until, uint32(wire.length), wire, encode(privateKeyPackageEncoder, privatePackage))
    return { name: packageName(ref), bytes, wire: toBase64(wire) }
  }

  function readPackage(bytes: Bytes): { isLastResort: boolean; until: number; own: OwnPackage } {
    const view = new DataView(bytes.buffer)
    const size = view.getUint32(9)
    const privatePackage = decode(privateKeyPackageDecoder, bytes.slice(13 + size))
    if (!privatePackage) throw new BrokenSeal()
    return {
      isLastResort: bytes[0] === 1,
      until: Number(view.getBigUint64(1)),
      own: { publicPackage: readKeyPackage(bytes.slice(13, 13 + size)), privatePackage },
    }
  }

  async function oldPackages(): Promise<string[]> {
    const { shelf } = ready()
    const old: string[] = []
    for (const name of await shelf.names('package:')) {
      const bytes = await shelf.read(name).catch(() => null)
      if (!bytes || Number(new DataView(bytes.buffer).getBigUint64(1)) < Date.now()) old.push(name)
    }
    return old
  }

  async function findPackage(refs: readonly Uint8Array[]): Promise<{ name: string; bytes: Bytes } | null> {
    for (const ref of refs) {
      const bytes = await ready().shelf.read(packageName(ref)).catch((error: unknown) => {
        if (error instanceof BrokenSeal) return null
        throw error
      })
      if (bytes) return { name: packageName(ref), bytes }
    }
    return null
  }

  async function keptMessages(): Promise<KeptMessage[]> {
    const { shelf } = ready()
    const kept: KeptMessage[] = []
    for (const name of await shelf.names('message:')) {
      const bytes = await shelf.read(name).catch(() => null)
      if (bytes) kept.push(readKept(bytes))
    }
    return kept.filter((one) => one.refused === null)
  }

  /** Signing out takes the words away, so the first search after it files them again. */
  async function fileAllWords(): Promise<void> {
    const { search, index } = ready()
    if (await search.read(ALL_FILED).catch(() => null)) return
    await index.add((await keptMessages()).map((message) => ({ place: `${message.room_id}:${message.seq}`, text: message.text })))
    await search.write(new Map([[ALL_FILED, Uint8Array.of(1)]]))
  }

  // Backup: what a new device cannot get anywhere else, newest messages first until it is full

  async function backupContent(): Promise<Bytes> {
    const { book, trust } = ready()
    const head = book.head()
    const content: BackupContent = { head: { sequence: head.sequence, hash: toHex(head.hash) }, trust: await trust.all(), messages: [] }
    let space = BACKUP_BYTES - utf8(JSON.stringify(content)).length
    for (const message of (await keptMessages()).sort((a, b) => b.sent_at.localeCompare(a.sent_at))) {
      space -= utf8(JSON.stringify(message)).length + 1
      if (space < 0) break
      // The page gets the code too, so a backup must not be a quicker way to read messages than reading them
      await pace()
      content.messages.push(message)
    }
    return utf8(JSON.stringify(content))
  }

  /** Read the key log to its end first. */
  async function restore(content: BackupContent): Promise<number> {
    const { shelf, book, trust, index } = ready()
    const standing = book.compare({ sequence: content.head.sequence, hash: fromHex(content.head.hash) })
    if (standing !== 'same') {
      throw new ChatProblem(
        'other_log',
        'The backup was not opened. The server shows another list of device keys than your own browser saw when it made this backup. Do not write anything here, and tell KenyaHELP in person or by phone.',
      )
    }
    await trust.put(content.trust)
    const names = new Set(await shelf.names('message:'))
    const missing = content.messages.filter((message) => !names.has(messageName(message.room_id, message.seq)))
    await shelf.write(new Map(missing.map((message) => [messageName(message.room_id, message.seq), utf8(JSON.stringify(message))])))
    await index.add(missing.map((message) => ({ place: `${message.room_id}:${message.seq}`, text: message.text })))
    return missing.length
  }

  const callContext = (request: CallKeyRequest, epoch: number) =>
    join(uuidBytes(request.room_id), uuidBytes(request.call_session_id), uint64(epoch), uint32(request.rejoin_seq))

  const handlers: Handlers = {
    open: async ({ user_id, take_over }) => {
      if (!(await places.hold(user_id, take_over))) return { kind: 'elsewhere' }
      working = null
      shelves = await places.open(user_id)
      stored = (await shelves.main.read(DEVICE)) as StoredDevice | null
      if (stored?.protection.kind === 'browser') await begin(stored, stored.protection.root, false)
      return describe()
    },

    draftDevice: async ({ user_id }) => {
      if (stored) throw new Error('This browser is a chat device already.')
      const identity = await newIdentity()
      const device_id = crypto.randomUUID()
      const salt = crypto.getRandomValues(new Uint8Array(32))
      draft = { device: { user_id, device_id, identity }, salt }
      const text = join(ENROL_LABEL, uuidBytes(user_id), uuidBytes(device_id), identity.publicKey)
      const challenge = new Uint8Array(await crypto.subtle.digest('SHA-256', text))
      return { device_id, public_key: copyOf(identity.publicKey), challenge, salt: copyOf(salt) }
    },

    keepDevice: async ({ passkey }) => {
      if (!draft || !shelves) throw new Error('No device is being added.')
      const { device, salt } = draft
      const root = await rootFrom(passkey ? passkey.secret : crypto.getRandomValues(new Uint8Array(32)))
      passkey?.secret.fill(0)
      const protection: Protection = passkey ? { kind: 'passkey', credential_id: passkey.credential_id, salt } : { kind: 'browser', root, salt }
      const kept: StoredDevice = { ...device, protection }
      await begin(kept, root, true)
      await shelves.main.write(new Map([[DEVICE, kept]]))
      stored = kept
      draft = null
      return describe()
    },

    unlock: async ({ secret }) => {
      if (!stored) throw new ChatProblem('not_added', 'This browser is not a chat device yet.')
      const root = await rootFrom(secret)
      secret.fill(0)
      await begin(stored, root, false)
      return describe()
    },

    dropWords: async () => {
      if (shelves) await clear(shelves.words)
      return null
    },

    forgetDevice: async () => {
      if (!shelves) return null
      for (const shelf of [shelves.main, shelves.words]) await clear(shelf)
      stored = null
      working = null
      return null
    },

    confirmDevice: async ({ device_id }) => {
      const { own, book } = ready()
      const other = book.device(device_id)
      if (!other || other.revoked || other.user_id !== own.userId) throw new ChatProblem('needs_log', 'The key log does not name that device yet.')
      const text = join(VOUCH_LABEL, uuidBytes(own.userId), uuidBytes(device_id), fromHex(other.public_key_hex))
      return { signature: toBase64(await signWith(own.identity, text)) }
    },

    makeKeyPackages: async ({ count, last_resort }) => {
      const { groups, shelf } = ready()
      const filed = []
      for (let made = 0; made < count; made += 1) filed.push(await filePackage(await groups.makePackage(), false))
      const spare = last_resort ? await filePackage(await groups.makePackage(), true) : null
      const changes = new Map<string, Bytes | null>((await oldPackages()).map((name) => [name, null]))
      for (const one of spare ? [...filed, spare] : filed) changes.set(one.name, one.bytes)
      await shelf.write(changes)
      return { packages: filed.map((one) => one.wire), last_resort: spare?.wire ?? null }
    },

    logPosition: async () => {
      const { book } = ready()
      return { sequence: book.head().sequence, forked: book.isForked() }
    },
    followLog: async (part) => {
      const { book } = ready()
      await book.follow(part, part.asked_after)
      return { sequence: book.head().sequence }
    },
    startLogAgain: async () => {
      await ready().book.startAgain()
      return describe()
    },
    peopleKeys: ({ user_ids }) => ready().trust.look(user_ids),
    safetyNumber: async ({ user_id }) => {
      const { trust, own } = ready()
      return { groups: await trust.safetyNumber(own.userId, user_id) }
    },
    acceptKeys: async ({ user_id, compared }) => {
      const { trust, own } = ready()
      await trust.accept(own.userId, user_id, compared)
      return null
    },

    startRoom: () => ready().talk.start(),
    nameRoom: async ({ group_id, room_id }) => {
      await ready().talk.name(group_id, room_id)
      return null
    },
    join: async ({ room_id, group_id, welcome }) => {
      const { groups, shelf, talk } = ready()
      const read = readWelcome(welcome)
      const found = read && (await findPackage(read.secrets.map((secret) => secret.newMember)))
      if (!found) throw new ChatProblem('not_found', 'This device no longer has the key it was invited with.')
      const { own: ownPackage, isLastResort } = readPackage(found.bytes)
      const state = await groups.welcomed(read, ownPackage).catch(() => {
        if (groups.missedDevice()) throw new ChatProblem('needs_log', 'The key log does not name one of the devices yet.')
        throw new ChatProblem('not_found', 'This invitation cannot be opened.')
      })
      const epoch = await talk.joined(room_id, fromBase64(group_id), state)
      if (!isLastResort) await shelf.write(new Map([[found.name, null]]))
      return { epoch, refresh_soon: isLastResort }
    },
    change: ({ room_id, add, remove }) => ready().talk.change(room_id, add, remove),
    rejoin: ({ room_id, group_info }) => ready().talk.rejoin(room_id, group_info),
    dropChange: async ({ room_id }) => {
      await ready().talk.dropChange(room_id)
      return null
    },
    standing: ({ room_id }) => ready().talk.standing(room_id),
    take: (asked) => ready().talk.take(asked),
    retrace: (asked) => ready().talk.retrace(asked),

    write: async ({ files, ...asked }) => {
      const attachments = files.map(({ handle, attachment_id }): SentFile => {
        const key = sealedFiles.get(handle)
        if (!key) throw new ChatProblem('not_found', 'Add the file again.')
        return { attachment_id, ...key }
      })
      return ready().talk.write(asked, attachments)
    },
    dropMessage: async ({ room_id, id }) => {
      await ready().talk.dropMessage(room_id, id)
      return null
    },
    readMessages: ({ room_id, before_seq, limit }) => ready().talk.readMessages(room_id, before_seq, Math.min(limit, DECRYPTS.most)),
    proveMessage: async ({ room_id, seq }) => proofOf(await ready().talk.kept(room_id, seq)),
    search: async ({ text }) => {
      const { index, talk } = ready()
      await fileAllWords()
      const hits = (await index.find(text)).slice(-MOST_FOUND)
      const words = wordsOf(text)
      const found = await Promise.all(
        hits.map((place) => {
          const [roomId, seq] = place.split(':')
          return talk.kept(roomId, Number(seq)).catch(() => null)
        }),
      )
      return found
        .filter((one) => one !== null && words.every((word) => wordsOf(one.text).some((other) => other.startsWith(word))))
        .map((one) => shown(one as KeptMessage))
        .sort((a, b) => b.sent_at.localeCompare(a.sent_at))
    },

    sealFile: async ({ bytes }) => {
      ready()
      const { ciphertext, key } = await sealFile(bytes)
      const handle = crypto.randomUUID()
      sealedFiles.set(handle, key)
      return { handle, ciphertext, sha256: key.ciphertext_sha256 }
    },
    openFile: async ({ room_id, seq, attachment_id, ciphertext }) => {
      const message = await ready().talk.kept(room_id, seq)
      const file = message.attachments.find((one) => one.attachment_id === attachment_id)
      if (!file) throw new ChatProblem('not_found', 'The message does not carry that file.')
      return openFile(file, ciphertext)
    },

    makeBackup: async () => {
      const code = newRecoveryCode()
      return { code, backup: await sealBackup(code, ready().own.userId, await backupContent()) }
    },
    openBackup: async ({ code, backup }) => ({ messages: await restore(JSON.parse(await openBackup(code, ready().own.userId, backup)) as BackupContent) }),

    shareCallKey: async (request) => {
      const { talk, own } = ready()
      if (!callPort) throw new Error('No call is waiting for a key.')
      const make = (epoch: number) => callContext(request, epoch)
      const raw = await talk.exportFor(request, CALL_KEY_LABEL, make, 32)
      const sas = await talk.exportFor(request, CALL_SAS_LABEL, make, 6)
      const key = await crypto.subtle.importKey('raw', raw, 'HKDF', false, ['deriveKey', 'deriveBits'])
      raw.fill(0)
      const { epoch, places } = await talk.places(request.room_id)
      const place = places.find((one) => one.device_id === own.deviceId)
      if (!place) throw new ChatProblem('not_found', 'This device is not in the conversation’s encryption.')
      const { room_id, call_session_id, rejoin_seq } = request
      const message: CallKeyMessage = { kind: 'call_key', room_id, call_session_id, rejoin_seq, epoch, own_leaf: place.leaf_index, members: places, key, sas }
      callPort.postMessage(message)
      return null
    },
  }

  // One at a time: two changes of one room's keys at once would lose one of them
  let queue: Promise<unknown> = Promise.resolve()
  return {
    answer: (name, input) => {
      const run = () => (handlers[name] as (given: typeof input) => Promise<ChatRequests[typeof name]['out']>)(input)
      const result = queue.then(run)
      queue = result.catch(() => undefined)
      return result
    },
    bindCallMediaPort: (port) => {
      callPort?.close()
      callPort = port
    },
  }
}
