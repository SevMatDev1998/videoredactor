import { useTranslation } from 'react-i18next'
import { trackUrl, videoUrl, type Job, type Track } from '../api/client'

const TRACKS: Track[] = ['voice', 'music']

export function SplitResult({ job }: { job: Job }) {
  const { t } = useTranslation()
  return (
    <div className="split">
      {job.title && <p className="youtube__title">{job.title}</p>}
      {TRACKS.map((track) => (
        <section key={track} className="split__track">
          <h3>{t(`split.${track}`)}</h3>
          <audio controls src={trackUrl(job.id, track)} aria-label={t(`split.${track}`)} />
          <a className="button button--ghost" href={trackUrl(job.id, track)} download>
            {t(`split.${track}Download`)}
          </a>
        </section>
      ))}
      {job.download_mode === 'video' && (
        <section className="split__track">
          <h3>{t('split.video')}</h3>
          <video
            className="clip__player"
            controls
            src={videoUrl(job.id)}
            aria-label={t('split.video')}
          />
          <a className="button" href={videoUrl(job.id)} download>
            {t('split.videoDownload')}
          </a>
        </section>
      )}
    </div>
  )
}
