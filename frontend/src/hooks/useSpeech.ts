import { useEffect, useRef, useState } from 'react'
import { createSpeech, getJob, type Heard, type Job, type Word } from '../api/client'
import type { TimeRange } from '../format'
import { nextPiece } from '../sentences'

export interface Speech {
  words: Word[]
  heard: Heard
  working: boolean
  error: string | null
}

const EMPTY: Speech = { words: [], heard: [], working: false, error: null }
const isActive = (job: Job) => job.status === 'queued' || job.status === 'processing'
const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

export function useSpeech(
  sourceId: string | null,
  duration: number | null,
  range: TimeRange | null,
  intervalMs = 2000,
): Speech {
  const [speech, setSpeech] = useState<Speech>(EMPTY)
  const wanted = useRef(range)

  useEffect(() => {
    wanted.current = range
  })

  useEffect(() => {
    if (!sourceId || !duration) return
    let cancelled = false
    const listen = async () => {
      let heard: Heard = []
      for (;;) {
        const piece = nextPiece(heard, duration, wanted.current)
        if (!piece) break
        setSpeech((now) => ({ ...now, working: true }))
        let job = await createSpeech(sourceId, ...piece)
        while (!cancelled && isActive(job)) {
          await wait(intervalMs)
          job = await getJob(job.id)
        }
        if (cancelled) return
        if (job.status === 'failed') {
          setSpeech((now) => ({ ...now, working: false, error: job.error }))
          return
        }
        const grew = JSON.stringify(job.heard) !== JSON.stringify(heard)
        heard = job.heard
        setSpeech({ words: job.words, heard, working: true, error: null })
        if (!grew) break
      }
      if (!cancelled) setSpeech((now) => ({ ...now, working: false }))
    }
    listen().catch((err: unknown) => {
      if (!cancelled) {
        setSpeech((now) => ({
          ...now,
          working: false,
          error: err instanceof Error ? err.message : String(err),
        }))
      }
    })
    return () => {
      cancelled = true
    }
  }, [sourceId, duration, intervalMs])

  return speech
}
