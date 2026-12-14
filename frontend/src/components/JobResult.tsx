import { videoUrl, type Job } from '../api/client'
import { useJob } from '../hooks/useJob'
import { JobProgress } from './JobProgress'
import { TranscriptView } from './TranscriptView'
import { useTranslation } from 'react-i18next'

interface Props {
  jobId: string
  pollIntervalMs?: number
  onBack: () => void
}

function FinishedVideo({ job }: { job: Job }) {
  const { t } = useTranslation()
  return (
    <div className="reel">
      <video
        className={job.kind === 'cleanup' ? 'clip__player' : 'reel__video'}
        controls
        src={videoUrl(job.id)}
        aria-label={t('result.video')}
      />
      <a className="button" href={videoUrl(job.id)} download>
        {t('result.download')}
      </a>
    </div>
  )
}

export function JobResult({ jobId, pollIntervalMs = 2000, onBack }: Props) {
  const { t } = useTranslation()
  const { job, error, lost } = useJob(jobId, pollIntervalMs)
  const finished = job?.status === 'done' || job?.status === 'failed'
  const problem = lost ? t('errors.lostResult') : (error ?? job?.error ?? null)

  return (
    <section className="upload">
      {job && !finished && !lost && <JobProgress job={job} />}
      {problem && (
        <p className="error" role="alert">
          {problem}
        </p>
      )}
      {job?.status === 'done' &&
        (job.kind === 'transcript' ? <TranscriptView job={job} /> : <FinishedVideo job={job} />)}
      {(finished || problem) && (
        <button type="button" className="button button--ghost" onClick={onBack}>
          {t('result.again')}
        </button>
      )}
    </section>
  )
}
