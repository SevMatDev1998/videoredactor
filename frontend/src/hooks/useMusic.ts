import { useCallback, useState } from 'react'
import type { MusicChoice } from '../api/client'
import { EMPTY_RANGE, readRange, type RangeText } from '../format'

const DEFAULT_MUSIC_VOLUME = 0.15

interface Track {
  file: File
  url: string
}

const toTrack = (file: File): Track => ({ file, url: URL.createObjectURL(file) })

export interface SavedMusic {
  file: File
  volume: number
  piece: RangeText
}

export function useMusic(saved: SavedMusic | null = null) {
  const [track, setTrack] = useState<Track | null>(() => (saved ? toTrack(saved.file) : null))
  const [volume, setVolume] = useState(saved?.volume ?? DEFAULT_MUSIC_VOLUME)
  const [piece, setPiece] = useState<RangeText>(saved?.piece ?? EMPTY_RANGE)
  const [loading, setLoading] = useState(false)
  const { range } = readRange(piece)

  const choose = useCallback(
    (file: File | null) => {
      if (track) URL.revokeObjectURL(track.url)
      setTrack(file ? toTrack(file) : null)
      setPiece(EMPTY_RANGE)
    },
    [track],
  )

  const choice: MusicChoice | null = track && range ? { file: track.file, volume, ...range } : null

  return {
    track,
    volume,
    piece,
    choice,
    ready: !loading && (track === null || range !== null),
    choose,
    setVolume,
    setPiece,
    setLoading,
  }
}

export type Music = ReturnType<typeof useMusic>
