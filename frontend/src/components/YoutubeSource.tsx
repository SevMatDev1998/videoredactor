import { useEffect, useRef, useState } from 'react'
import { createDownload, videoUrl, type DownloadMode, type Job } from '../api/client'
import { useRenderJob } from '../hooks/useRenderJob'
import { JobProgress } from './JobProgress'
import { useTranslation } from 'react-i18next'

interface Props {
  mode: DownloadMode
  disabled: boolean
  onFile: (file: File) => void
  onBusyChange?: (busy: boolean) => void
  linkName?: string
  loadName?: string
  pollIntervalMs?: number
}

const FILE_TYPES: Record<DownloadMode, { extension: string; type: string }> = {
  video: { extension: 'mp4', type: 'video/mp4' },
  audio: { extension: 'm4a', type: 'audio/mp4' },
}

async function fetchFile(job: Job, mode: DownloadMode, failure: string): Promise<File> {
  const response = await fetch(videoUrl(job.id))
  if (!response.ok) throw new Error(failure)
  const { extension, type } = FILE_TYPES[mode]
  return new File([await response.arrayBuffer()], `${job.title ?? 'youtube'}.${extension}`, {
    type,
  })
}

export function YoutubeSource({
  mode,
  disabled,
  onFile,
  onBusyChange,
  linkName,
  loadName,
  pollIntervalMs = 2000,
}: Props) {
  const { t } = useTranslation()
  const [url, setUrl] = useState('')
  const [fetching, setFetching] = useState(false)
  const [fetchError, setFetchError] = useState<string | null>(null)
  const taken = useRef<string | null>(null)
  const download = useRenderJob(pollIntervalMs)
  const done = download.job?.status === 'done' ? download.job : null
  const link = url.trim()
  const loading = download.busy || fetching
  const busy = disabled || loading
  const error = download.error ?? fetchError

  useEffect(() => {
    if (!done || taken.current === done.id) return
    taken.current = done.id
    setFetching(true)
    fetchFile(done, mode, t('errors.fetchDownload'))
      .then(onFile)
      .catch((err: unknown) =>
        setFetchError(err instanceof Error ? err.message : t('errors.fetchVideo')),
      )
      .finally(() => setFetching(false))
  }, [done, mode, onFile, t])

  useEffect(() => onBusyChange?.(loading), [loading, onBusyChange])

  const load = () => {
    if (!link) return
    setFetchError(null)
    void download.start(() => createDownload(link, mode))
  }

  return (
    <div className="youtube-source">
      <label className="field">
        <span>{t('youtube.orLink')}</span>
        <input
          className="youtube__url"
          type="url"
          aria-label={linkName ?? t('common.videoLink')}
          placeholder={t('common.linkPlaceholder')}
          value={url}
          disabled={busy}
          onChange={(event) => setUrl(event.target.value)}
        />
      </label>
      <button
        type="button"
        className="button button--ghost"
        disabled={!link || busy}
        onClick={load}
      >
        {loadName ?? t('youtube.load')}
      </button>
      {download.uploading && <p className="status">{t('common.sendingLink')}</p>}
      {download.job && !download.finished && <JobProgress job={download.job} />}
      {fetching && (
        <p className="status">
          {t(mode === 'audio' ? 'common.uploadingFiles' : 'common.uploadingVideo')}
        </p>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </div>
  )
}
