import { useState } from 'react'
import type { Job } from '../api/client'
import { useJob } from './useJob'
import i18n from '../i18n'

export function useRenderJob(pollIntervalMs: number) {
  const [jobId, setJobId] = useState<string | null>(null)
  const [uploading, setUploading] = useState(false)
  const [uploadError, setUploadError] = useState<string | null>(null)
  const { job, error: pollError } = useJob(jobId, pollIntervalMs)

  const waiting = jobId !== null && !job && !pollError
  const processing = job?.status === 'queued' || job?.status === 'processing'
  const finished = job?.status === 'done' || job?.status === 'failed'

  const start = async (create: () => Promise<Job>) => {
    setUploading(true)
    setUploadError(null)
    try {
      setJobId((await create()).id)
    } catch (err) {
      setUploadError(err instanceof Error ? err.message : i18n.t('errors.upload'))
    } finally {
      setUploading(false)
    }
  }

  const reset = () => {
    setJobId(null)
    setUploadError(null)
  }

  return {
    job,
    uploading,
    finished,
    busy: uploading || waiting || processing,
    error: uploadError ?? pollError ?? job?.error ?? null,
    start,
    reset,
  }
}

export type RenderJob = ReturnType<typeof useRenderJob>
