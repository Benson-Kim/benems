import { MicOff, SignalLow } from 'lucide-react'
import type { MediaPerson, Stream } from '../api/media'
import type { Call } from '../api/types'
import { MOST_TILES, tilesOf, type Tile } from '../model/tiles'
import { Picture, Sound } from './parts'

const initials = (name: string) =>
  name
    .split(/\s+/)
    .slice(0, 2)
    .map((word) => word.charAt(0).toUpperCase())
    .join('')

function OneTile({ tile }: Readonly<{ tile: Tile }>) {
  const { name, stream, isScreen, isSpeaking, isMuted, hasPoorLine } = tile
  return (
    <li
      className={`relative flex aspect-video items-center justify-center overflow-hidden rounded-xl bg-brand-navy text-white ${isScreen ? 'sm:col-span-full' : ''} ${
        isSpeaking ? 'ring-4 ring-success' : ''
      }`}
    >
      {stream ? (
        <Picture stream={stream} label={isScreen ? name : `Camera of ${name}`} />
      ) : (
        <span aria-hidden="true" className="flex size-16 items-center justify-center rounded-full bg-white/15 text-xl font-semibold">
          {initials(name)}
        </span>
      )}
      <span className="absolute bottom-2 left-2 flex max-w-[calc(100%-1rem)] items-center gap-1.5 rounded-md bg-brand-navy/80 px-2 py-1 text-xs">
        <span className="truncate">{name}</span>
        {isMuted && !isScreen && <MicOff className="size-3.5 shrink-0" role="img" aria-label="Microphone off" />}
        {hasPoorLine && <SignalLow className="size-3.5 shrink-0" role="img" aria-label="Poor connection" />}
      </span>
    </li>
  )
}

interface Props {
  call: Call
  people: readonly MediaPerson[]
  streams: readonly Stream[]
}

export function Tiles({ call, people, streams }: Readonly<Props>) {
  const tiles = tilesOf(call, people, streams)
  const left = tiles.length - MOST_TILES
  return (
    <div className="space-y-2">
      <ul aria-label="People in the call" className="grid grid-cols-1 gap-3 sm:grid-cols-2 2xl:grid-cols-3">
        {tiles.slice(0, MOST_TILES).map((tile) => (
          <OneTile key={tile.id} tile={tile} />
        ))}
      </ul>
      {left > 0 && <p className="text-sm text-ink-soft">And {left} more. You hear everyone.</p>}
    </div>
  )
}

/** Everyone else's sound, played whether or not their tile is on screen. */
export function Sounds({ streams }: Readonly<Pick<Props, 'streams'>>) {
  return streams
    .filter((stream) => !stream.isLocal && (stream.source === 'microphone' || stream.source === 'screen_sound'))
    .map((stream) => <Sound key={stream.id} stream={stream} />)
}
