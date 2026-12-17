import type { Job } from '../api/client'
import { useTranslation } from 'react-i18next'

const KINDS = ['voiceover', 'download', 'scan', 'cleanup', 'edit', 'publish', 'split'] as const

type LabeledKind = (typeof KINDS)[number]

const isLabeled = (kind: Job['kind']): kind is LabeledKind => KINDS.some((item) => item === kind)

export function JobProgress({ job }: { job: Job }) {
  const { t } = useTranslation()
  const percent = Math.round(job.progress * 100)
  const importing = job.kind === 'download' && !job.source_url
  const label =
    importing && job.status === 'processing'
      ? t('progress.import')
      : job.status === 'processing' && isLabeled(job.kind)
        ? t(`progress.${job.kind}`)
        : t(`progress.${job.status}`)
  return (
    <div className="progress">
      <div className="progress__label">
        <span>{label}</span>
        <span>{percent}%</span>
      </div>
      <progress max={100} value={percent} aria-label={t('progress.label')} />
    </div>
  )
}
