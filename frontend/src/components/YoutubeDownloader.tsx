import { useState } from 'react'
import { createDownload, videoUrl, type DownloadMode, type Job } from '../api/client'
import { useRenderJob } from '../hooks/useRenderJob'
import { JobProgress } from './JobProgress'
import { useTranslation } from 'react-i18next'

interface Props {
  pollIntervalMs?: number
  onMakeClip: (job: Job) => void
}

const MODES: DownloadMode[] = ['video', 'audio']

export function YoutubeDownloader({ pollIntervalMs = 2000, onMakeClip }: Props) {
  const { t } = useTranslation()
  const [url, setUrl] = useState('')
  const [mode, setMode] = useState<DownloadMode>('video')
  const download = useRenderJob(pollIntervalMs)
  const { job, uploading, finished, busy, error } = download
  const link = url.trim()

  const submit = () => {
    if (link) void download.start(() => createDownload(link, mode))
  }

  return (
    <section className="upload">
      <label className="field">
        <span>{t('common.linkLabel')}</span>
        <input
          className="youtube__url"
          type="url"
          aria-label={t('common.videoLink')}
          placeholder={t('common.linkPlaceholder')}
          value={url}
          disabled={busy}
          onChange={(event) => setUrl(event.target.value)}
        />
      </label>

      <label className="field">
        <span>{t('youtube.what')}</span>
        <select
          aria-label={t('youtube.what')}
          value={mode}
          disabled={busy}
          onChange={(event) => setMode(event.target.value as DownloadMode)}
        >
          {MODES.map((option) => (
            <option key={option} value={option}>
              {t(`youtube.${option}`)}
            </option>
          ))}
        </select>
      </label>

      <button type="button" className="button" disabled={!link || busy} onClick={submit}>
        {t('youtube.download')}
      </button>

      {uploading && <p className="status">{t('common.sendingLink')}</p>}
      {job && !finished && <JobProgress job={job} />}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {job?.status === 'done' && (
        <div className="reel">
          <p className="youtube__title">{job.title}</p>
          {job.download_mode === 'audio' ? (
            <audio controls src={videoUrl(job.id)} aria-label={t('youtube.downloadedAudio')} />
          ) : (
            <video
              className="reel__video"
              controls
              src={videoUrl(job.id)}
              aria-label={t('youtube.downloadedVideo')}
            />
          )}
          <a className="button" href={videoUrl(job.id)} download>
            {t('youtube.save')}
          </a>
          {job.download_mode === 'video' && (
            <button type="button" className="button button--ghost" onClick={() => onMakeClip(job)}>
              {t('common.makeClip')}
            </button>
          )}
        </div>
      )}
    </section>
  )
}
