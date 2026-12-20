import { useEffect, useRef, useState, type Dispatch, type SetStateAction } from 'react'
import { formatClock, parseTime, readRange, type RangeText } from '../format'
import { isHeard, snapEnd, snapStart } from '../sentences'
import { useSpeech, type Speech } from './useSpeech'

const clockDown = (seconds: number) => formatClock(Math.floor(seconds * 10) / 10)
const clockUp = (seconds: number) => formatClock(Math.ceil(seconds * 10) / 10)

function snapRange(speech: Speech, value: RangeText, key: keyof RangeText): RangeText {
  const start = parseTime(value.start)
  const end = parseTime(value.end)
  if (key === 'start' && start !== null && isHeard(speech.heard, start, start)) {
    return { ...value, start: clockDown(snapStart(speech.words, start)) }
  }
  if (key === 'end' && end !== null && isHeard(speech.heard, end, end)) {
    return { ...value, end: clockUp(snapEnd(speech.words, end, start ?? 0)) }
  }
  return value
}

const snapBoth = (speech: Speech, value: RangeText) =>
  snapRange(speech, snapRange(speech, value, 'start'), 'end')

export function useSentenceRange(
  sourceId: string | null,
  duration: number | null,
  rangeText: RangeText,
  setRangeText: Dispatch<SetStateAction<RangeText>>,
  intervalMs?: number,
) {
  const { range } = readRange(rangeText)
  const speech = useSpeech(sourceId, duration, range, intervalMs)
  const [snap, setSnap] = useState(true)
  const lastHeard = useRef(speech.heard)

  useEffect(() => {
    const before = lastHeard.current
    lastHeard.current = speech.heard
    if (!snap || before === speech.heard) return
    setRangeText((current) => {
      const { range: chosen } = readRange(current)
      if (chosen?.start === undefined || chosen.end === undefined) return current
      const arrived =
        isHeard(speech.heard, chosen.start, chosen.end) &&
        !isHeard(before, chosen.start, chosen.end)
      return arrived ? snapBoth(speech, current) : current
    })
  }, [speech, snap, setRangeText])

  return {
    speech,
    snap,
    adjust: (value: RangeText, key: keyof RangeText) =>
      snap ? snapRange(speech, value, key) : value,
    changeSnap: (next: boolean) => {
      setSnap(next)
      if (next) setRangeText((current) => snapBoth(speech, current))
    },
    pickWord: (key: keyof RangeText, seconds: number) =>
      setRangeText((current) => ({
        ...current,
        [key]: key === 'start' ? clockDown(seconds) : clockUp(seconds),
      })),
  }
}
