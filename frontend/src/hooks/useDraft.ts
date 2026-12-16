import { useEffect, useState } from 'react'
import { getCurrentEdit, getJob, getMusic, type Job } from '../api/client'
import { toRangeText } from '../format'
import type { SavedMusic } from './useMusic'

export interface Draft {
  edit: Job
  source: Job
  music: SavedMusic | null
}

async function loadDraft(): Promise<Draft | null> {
  const edit = await getCurrentEdit()
  if (!edit?.source_job) return null
  const [source, file] = await Promise.all([getJob(edit.source_job), getMusic(edit)])
  const music = file && {
    file,
    volume: edit.music_volume ?? 0,
    piece: toRangeText(edit.music_start, edit.music_end),
  }
  return { edit, source, music }
}

export function useDraft() {
  const [draft, setDraft] = useState<Draft | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    loadDraft()
      .then((loaded) => {
        if (!cancelled) setDraft(loaded)
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(err instanceof Error ? err.message : String(err))
      })
    return () => {
      cancelled = true
    }
  }, [])

  return { draft, error }
}
