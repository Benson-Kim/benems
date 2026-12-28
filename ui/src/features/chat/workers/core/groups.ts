import {
  createApplicationMessage,
  createCommit,
  createGroup,
  createGroupInfoWithExternalPubAndRatchetTree,
  decode,
  defaultCredentialTypes,
  defaultKeyPackageEqualityConfig,
  defaultPaddingConfig,
  defaultProposalTypes,
  encode,
  generateKeyPackageWithKey,
  getLeafNodeAt,
  joinGroup,
  joinGroupExternal,
  makeCustomExtension,
  mlsExporter,
  mlsMessageDecoder,
  mlsMessageEncoder,
  nodeTypes,
  processMessage,
  protocolVersions,
  senderTypes,
  ValidationError,
  wireformats,
  type AuthenticationService,
  type ClientState,
  type Credential,
  type Extension,
  type KeyPackage,
  type MlsContext,
  type MlsMessage,
  type PrivateKeyPackage,
  type Proposal,
  type Welcome,
} from 'ts-mls'
import { copyOf, fromBase64, toHex, type Bytes } from '../../model/bytes'
import { decodeHead, encodeHead, type LogHead } from '../../model/keyLog'
import { deviceName, readDeviceName, type LogBook } from './logBook'
import { KEY_STAYS_IN_THE_BROWSER, SUITE_ID, suiteFor, type Identity } from './suite'

/** Where a room's shared state carries the newest entry of the key log its last committer saw. */
const LOG_HEAD_EXTENSION = 0xf0a1
const DAY = 86_400
const HOUR = 3600
/** The server takes keys that end within 30 days. A day less leaves room for clocks that disagree. */
const PACKAGE_DAYS = 29

export interface Own {
  userId: string
  deviceId: string
  identity: Identity
}

export interface OwnPackage {
  publicPackage: KeyPackage
  privatePackage: PrivateKeyPackage
}

export interface PreparedChange {
  state: ClientState
  wire: Bytes
  groupInfo: Bytes
  welcome: Bytes | null
}

export type Received =
  | { kind: 'state'; state: ClientState; removed: boolean; head: LogHead | null }
  | { kind: 'message'; state: ClientState; plaintext: Bytes; bound: Bytes; sender: { user_id: string; device_id: string } | null }

export interface Groups {
  makePackage(): Promise<OwnPackage>
  start(groupId: Bytes, head: LogHead): Promise<{ state: ClientState; groupInfo: Bytes }>
  welcomed(welcome: Welcome, own: OwnPackage): Promise<ClientState>
  change(state: ClientState, add: KeyPackage[], remove: number[], head: LogHead): Promise<PreparedChange>
  rejoin(groupInfo: Bytes, head: LogHead): Promise<PreparedChange>
  seal(state: ClientState, plaintext: Bytes, bound: Bytes): Promise<{ state: ClientState; wire: Bytes }>
  receive(state: ClientState, wire: Bytes): Promise<Received>
  export(state: ClientState, label: string, context: Bytes, length: number): Promise<Bytes>
  /** Whether the last refusal was for a device the log book does not name yet. */
  missedDevice(): boolean
}

const version = protocolVersions.mls10
const written = (message: MlsMessage): Bytes => copyOf(encode(mlsMessageEncoder, message))

export function readWire(bytes: Uint8Array): MlsMessage {
  const message = decode(mlsMessageDecoder, bytes)
  if (!message) throw new Error('This is not a message of the group protocol.')
  return message
}

export const writeKeyPackage = (keyPackage: KeyPackage): Bytes => written({ version, wireformat: wireformats.mls_key_package, keyPackage })

export function readKeyPackage(bytes: Uint8Array): KeyPackage {
  const message = readWire(bytes)
  if (message.wireformat !== wireformats.mls_key_package) throw new Error('This is not a key package.')
  return message.keyPackage
}

/** Null when these are not the bytes of an invitation. */
export function readWelcome(text: string): Welcome | null {
  try {
    const message = readWire(fromBase64(text))
    return message.wireformat === wireformats.mls_welcome ? message.welcome : null
  } catch {
    return null
  }
}

const identityOf = (credential: Credential) =>
  credential.credentialType === defaultCredentialTypes.basic && 'identity' in credential ? readDeviceName(credential.identity) : null

export const deviceOfPackage = (keyPackage: KeyPackage) => identityOf(keyPackage.leafNode.credential)
export const deviceAt = (state: ClientState, leaf: number) => identityOf(getLeafNodeAt(state, leaf).credential)

/** Who holds a place in the group, as its own state says and not as the server does. */
export const membersOf = (state: ClientState) =>
  state.ratchetTree.flatMap((node) => (node?.nodeType === nodeTypes.leaf ? [identityOf(node.leaf.credential)] : []))

/** The same with the number of each place. Members sit at every other position of the tree. */
export const placesOf = (state: ClientState) =>
  state.ratchetTree.flatMap((node, at) => {
    const name = node?.nodeType === nodeTypes.leaf ? identityOf(node.leaf.credential) : null
    return name ? [{ leaf_index: at / 2, ...name }] : []
  })

const headExtension = (head: LogHead) => makeCustomExtension({ extensionType: LOG_HEAD_EXTENSION, extensionData: encodeHead(head) })

/** The newest entry of the key log that the room's last committer saw. */
export function headOf(state: ClientState): LogHead | null {
  const extensions: readonly Extension[] = state.groupContext.extensions
  const found = extensions.find((extension) => extension.extensionType === LOG_HEAD_EXTENSION)
  return found?.extensionData instanceof Uint8Array ? decodeHead(found.extensionData) : null
}

export async function groupsFor(own: Own, book: LogBook): Promise<Groups> {
  let missed = false
  const cipherSuite = await suiteFor(own.identity)

  // The server hands out every key here, so the one a device uses must be the one the public log has for it
  const authService: AuthenticationService = {
    batchSize: 200,
    validateCredentialBatch: (batches) => {
      missed = false
      for (const item of batches.flat()) {
        const name = identityOf(item.credential)
        const logged = name && book.device(name.device_id)
        if (!logged) {
          missed = true
          return Promise.resolve({ kind: 'error', error: 'The key log does not name this device.' })
        }
        if (logged.user_id !== name.user_id || logged.public_key_hex !== toHex(item.signaturePublicKey)) {
          return Promise.resolve({ kind: 'error', error: 'The key log has another key for this device.' })
        }
      }
      return Promise.resolve({ kind: 'ok' })
    },
  }

  const context: MlsContext = {
    cipherSuite,
    authService,
    clientConfig: {
      // The server puts messages and changes in one order, so a message of an earlier epoch never comes late
      keyRetentionConfig: { retainKeysForGenerations: 10, retainKeysForEpochs: 0, maximumForwardRatchetSteps: 1000 },
      lifetimeConfig: { maximumTotalLifetime: BigInt(30 * DAY), validateLifetimeOnReceive: false },
      keyPackageEqualityConfig: defaultKeyPackageEqualityConfig,
      paddingConfig: defaultPaddingConfig,
    },
  }

  const makePackage = (): Promise<OwnPackage> => {
    const now = Math.floor(Date.now() / 1000)
    return generateKeyPackageWithKey({
      credential: { credentialType: defaultCredentialTypes.basic, identity: deviceName(own.userId, own.deviceId) },
      capabilities: {
        versions: [version],
        ciphersuites: [SUITE_ID],
        extensions: [LOG_HEAD_EXTENSION],
        proposals: [],
        credentials: [defaultCredentialTypes.basic],
      },
      lifetime: { notBefore: BigInt(now - HOUR), notAfter: BigInt(now + PACKAGE_DAYS * DAY) },
      signatureKeyPair: { signKey: KEY_STAYS_IN_THE_BROWSER, publicKey: own.identity.publicKey },
      cipherSuite,
    })
  }

  const describe = async (state: ClientState): Promise<Bytes> =>
    written({ version, wireformat: wireformats.mls_group_info, groupInfo: await createGroupInfoWithExternalPubAndRatchetTree(state, [], cipherSuite) })

  return {
    makePackage,
    missedDevice: () => missed,
    start: async (groupId, head) => {
      const { publicPackage, privatePackage } = await makePackage()
      const state = await createGroup({
        context,
        groupId,
        keyPackage: publicPackage,
        privateKeyPackage: privatePackage,
        extensions: [headExtension(head)],
      })
      return { state, groupInfo: await describe(state) }
    },
    welcomed: (welcome, { publicPackage, privatePackage }) => {
      missed = false
      return joinGroup({ context, welcome, keyPackage: publicPackage, privateKeys: privatePackage })
    },
    change: async (state, add, remove, head) => {
      const extraProposals: Proposal[] = [
        ...remove.map((removed): Proposal => ({ proposalType: defaultProposalTypes.remove, remove: { removed } })),
        ...add.map((keyPackage): Proposal => ({ proposalType: defaultProposalTypes.add, add: { keyPackage } })),
        { proposalType: defaultProposalTypes.group_context_extensions, groupContextExtensions: { extensions: [headExtension(head)] } },
      ]
      const { newState, commit, welcome } = await createCommit({ context, state, extraProposals, wireAsPublicMessage: true, ratchetTreeExtension: true })
      return { state: newState, wire: written(commit), groupInfo: await describe(newState), welcome: welcome ? written(welcome) : null }
    },
    rejoin: async (bytes, head) => {
      const message = readWire(bytes)
      if (message.wireformat !== wireformats.mls_group_info) throw new Error('This does not describe a group.')
      const { groupInfo } = message
      const { publicPackage, privatePackage } = await makePackage()
      const joining = { context, groupInfo, keyPackage: publicPackage, privateKeys: privatePackage, authenticatedData: encodeHead(head) }
      // Giving up this device's old place fails when it has none, for example after it was taken out
      const { commit, newState } = await joinGroupExternal({ ...joining, resync: true }).catch((error: unknown) => {
        if (error instanceof ValidationError) return joinGroupExternal({ ...joining, resync: false })
        throw error
      })
      return { state: newState, wire: written(commit), groupInfo: await describe(newState), welcome: null }
    },
    seal: async (state, plaintext, bound) => {
      const { newState, message } = await createApplicationMessage({ context, state, message: plaintext, authenticatedData: bound })
      return { state: newState, wire: written(message) }
    },
    receive: async (state, wire) => {
      const message = readWire(wire)
      if (message.wireformat !== wireformats.mls_private_message && message.wireformat !== wireformats.mls_public_message) {
        throw new Error('This is not a message to the group.')
      }
      const result = await processMessage({ context, state, message })
      if (result.kind === 'applicationMessage') {
        return {
          kind: 'message',
          state: result.newState,
          plaintext: copyOf(result.message),
          bound: copyOf(result.aad),
          sender: deviceAt(state, result.senderLeafIndex),
        }
      }
      const isRejoining =
        message.wireformat === wireformats.mls_public_message &&
        message.publicMessage.content.sender.senderType === senderTypes.new_member_commit
      const head = isRejoining ? decodeHead(result.aad) : headOf(result.newState)
      return { kind: 'state', state: result.newState, removed: result.newState.groupActiveState.kind === 'removedFromGroup', head }
    },
    export: async (state, label, exportContext, length) =>
      copyOf(await mlsExporter(state.keySchedule.exporterSecret, label, exportContext, length, cipherSuite)),
  }
}
