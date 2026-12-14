import { useEffect, useState } from 'react'
import { ApiError, getJob, type Job } from '../api/client'
import i18n from '../i18n'

interface JobState {
  jobId: string | null
  job: Job | null
  error: string | null
  lost: boolean
}

const isActive = (job: Job) => job.status === 'queued' || job.status === 'processing'

export function useJob(jobId: string | null, intervalMs = 2000) {
  const [state, setState] = useState<JobState>({
    jobId: null,
    job: null,
    error: null,
    lost: false,
  })

  useEffect(() => {
    if (!jobId) return
    let cancelled = false
    let timer: ReturnType<typeof setTimeout> | undefined

    const poll = async () => {
      try {
        const job = await getJob(jobId)
        if (cancelled) return
        setState({ jobId, job, error: null, lost: false })
        if (isActive(job)) timer = setTimeout(poll, intervalMs)
      } catch (err) {
        if (cancelled) return
        const lost = err instanceof ApiError && err.status === 404
        const message = lost || !(err instanceof Error) ? i18n.t('errors.lostJob') : err.message
        setState((prev) => ({
          jobId,
          job: prev.jobId === jobId ? prev.job : null,
          error: message,
          lost,
        }))
        if (!lost) timer = setTimeout(poll, intervalMs)
      }
    }

    void poll()
    return () => {
      cancelled = true
      clearTimeout(timer)
    }
  }, [jobId, intervalMs])

  const current = state.jobId === jobId
  return {
    job: current ? state.job : null,
    error: current ? state.error : null,
    lost: current && state.lost,
  }
}
