import { videoUrl, type Job } from '../api/client'
import { useJob } from '../hooks/useJob'
import { JobProgress } from './JobProgress'
import { NewReel } from './NewReel'
import { PublishPanel } from './PublishPanel'
import { SplitResult } from './SplitResult'
import { TranscriptView } from './TranscriptView'
import { useTranslation } from 'react-i18next'

interface Props {
  jobId: string
  pollIntervalMs?: number
  onBack: () => void
  onNew?: () => void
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
      <div className="reel__side">
        <a className="button" href={videoUrl(job.id)} download>
          {t('result.download')}
        </a>
        <PublishPanel job={job} />
      </div>
    </div>
  )
}

function FinishedJob({ job }: { job: Job }) {
  if (job.kind === 'transcript') return <TranscriptView job={job} />
  if (job.kind === 'split') return <SplitResult job={job} />
  return <FinishedVideo job={job} />
}

export function JobResult({ jobId, pollIntervalMs = 2000, onBack, onNew }: Props) {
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
      {job?.status === 'done' && <FinishedJob job={job} />}
      {(finished || problem) && (
        <div className="result-actions">
          <button type="button" className="button button--ghost" onClick={onBack}>
            {t(onNew ? 'result.change' : 'result.again')}
          </button>
          {onNew && <NewReel onNew={onNew} />}
        </div>
      )}
    </section>
  )
}
