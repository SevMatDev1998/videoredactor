import type { Heard, Word } from './api/client'
import type { TimeRange } from './format'

const SENTENCE_END = /[.!?…]["'»)\]]*$/
const PAUSE_SECONDS = 1.5
const LEAD_SECONDS = 0.15
const TAIL_SECONDS = 0.3
const SNAP_LIMIT_SECONDS = 10
const SHORTEST_SECONDS = 0.3
const WINDOW_SECONDS = 120
const PIECE_SECONDS = 300

const endsSentence = (words: Word[], index: number) => {
  const word = words[index]
  const next = words[index + 1]
  if (!word || !next) return true
  return SENTENCE_END.test(word.text.trim()) || next.start - word.end > PAUSE_SECONDS
}

function nearest(times: number[], target: number): number {
  const best = times.reduce<number | null>(
    (found, time) =>
      found === null || Math.abs(time - target) < Math.abs(found - target) ? time : found,
    null,
  )
  return best !== null && Math.abs(best - target) <= SNAP_LIMIT_SECONDS ? best : target
}

export function wordStart(words: Word[], index: number): number {
  const word = words[index]
  if (!word) return 0
  return Math.max(word.start - LEAD_SECONDS, words[index - 1]?.end ?? 0, 0)
}

export function wordEnd(words: Word[], index: number): number {
  const word = words[index]
  if (!word) return 0
  return Math.min(word.end + TAIL_SECONDS, words[index + 1]?.start ?? Infinity)
}

export function snapStart(words: Word[], time: number): number {
  const starts = words.flatMap((_, index) =>
    index === 0 || endsSentence(words, index - 1) ? [wordStart(words, index)] : [],
  )
  return nearest(starts, time)
}

export function snapEnd(words: Word[], time: number, start: number): number {
  const ends = words.flatMap((_, index) => {
    const end = wordEnd(words, index)
    return endsSentence(words, index) && end > start + SHORTEST_SECONDS ? [end] : []
  })
  return nearest(ends, time)
}

export function isHeard(heard: Heard, start: number, end: number): boolean {
  return heard.some(([left, right]) => left <= start && end <= right)
}

export function heardShare(heard: Heard, duration: number): number {
  if (!duration) return 0
  const total = heard.reduce(
    (sum, [left, right]) => sum + Math.max(0, Math.min(right, duration) - Math.max(left, 0)),
    0,
  )
  return Math.min(total / duration, 1)
}

function missing(heard: Heard, start: number, end: number): [number, number][] {
  const gaps: [number, number][] = []
  let cursor = start
  for (const [left, right] of [...heard].sort((a, b) => a[0] - b[0])) {
    if (right <= cursor || left >= end) continue
    if (left > cursor) gaps.push([cursor, left])
    cursor = Math.max(cursor, right)
  }
  if (cursor < end) gaps.push([cursor, end])
  return gaps
}

export function nextPiece(
  heard: Heard,
  duration: number,
  range: TimeRange | null,
): [number, number] | null {
  if (range?.start !== undefined && range.end !== undefined) {
    const around = missing(
      heard,
      Math.max(0, range.start - WINDOW_SECONDS),
      Math.min(duration, range.end + WINDOW_SECONDS),
    )
    if (around[0]) return around[0]
  }
  const center = range?.start !== undefined && range.end !== undefined
    ? (range.start + range.end) / 2
    : 0
  const ranked = missing(heard, 0, duration)
    .map(([left, right]) => {
      const before = right <= center
      return { left, right, before, distance: before ? center - right : Math.max(0, left - center) }
    })
    .sort((a, b) => a.distance - b.distance || Number(a.before) - Number(b.before))
  const gap = ranked[0]
  if (!gap) return null
  return gap.before
    ? [Math.max(gap.left, gap.right - PIECE_SECONDS), gap.right]
    : [gap.left, Math.min(gap.right, gap.left + PIECE_SECONDS)]
}
