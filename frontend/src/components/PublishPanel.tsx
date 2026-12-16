import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  getInstagramAccount,
  publishVideo,
  type InstagramAccount,
  type Job,
  type PublishTarget,
} from '../api/client'
import { useRenderJob } from '../hooks/useRenderJob'
import { JobProgress } from './JobProgress'

const TARGETS: PublishTarget[] = ['reels', 'stories']
const MAX_CAPTION_LENGTH = 2200

interface Props {
  job: Job
  pollIntervalMs?: number
}

export function PublishPanel({ job, pollIntervalMs = 2000 }: Props) {
  const { t } = useTranslation()
  const [account, setAccount] = useState<InstagramAccount | null>(null)
  const [connectionError, setConnectionError] = useState<string | null>(null)
  const [target, setTarget] = useState<PublishTarget>('reels')
  const [caption, setCaption] = useState('')
  const post = useRenderJob(pollIntervalMs)

  useEffect(() => {
    let cancelled = false
    getInstagramAccount().then(
      (found) => {
        if (!cancelled) setAccount(found)
      },
      (err: Error) => {
        if (!cancelled) setConnectionError(err.message)
      },
    )
    return () => {
      cancelled = true
    }
  }, [])

  const error = connectionError ?? post.error
  if (!account && !error) return null

  const published = post.job?.status === 'done'

  return (
    <section className="publish">
      <h3 className="publish__title">{t('publish.title')}</h3>
      {published && post.job && (
        <div className="result-actions">
          <span className="status">{t('publish.done')}</span>
          {post.job.post_url && (
            <a className="button" href={post.job.post_url} target="_blank" rel="noreferrer">
              {t('publish.open')}
            </a>
          )}
          <button type="button" className="button button--ghost" onClick={post.reset}>
            {t('publish.again')}
          </button>
        </div>
      )}
      {account && !published && (
        <>
          <label className="field">
            <span>{t('publish.target')}</span>
            <select
              value={target}
              disabled={post.busy}
              onChange={(event) => setTarget(event.target.value as PublishTarget)}
            >
              {TARGETS.map((item) => (
                <option key={item} value={item}>
                  {t(`publish.${item}`)}
                </option>
              ))}
            </select>
          </label>
          {target === 'reels' && (
            <label className="field">
              <span>{t('publish.caption')}</span>
              <textarea
                className="voiceover__text"
                rows={4}
                maxLength={MAX_CAPTION_LENGTH}
                value={caption}
                disabled={post.busy}
                placeholder={t('publish.captionPlaceholder')}
                onChange={(event) => setCaption(event.target.value)}
              />
            </label>
          )}
          <button
            type="button"
            className="button"
            disabled={post.busy}
            onClick={() =>
              void post.start(() => publishVideo(job, target, target === 'reels' ? caption : null))
            }
          >
            {t('publish.submit', { username: account.username })}
          </button>
        </>
      )}
      {post.busy && (
        <>
          {post.job && <JobProgress job={post.job} />}
          <p className="status">{t('publish.wait')}</p>
        </>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </section>
  )
}
