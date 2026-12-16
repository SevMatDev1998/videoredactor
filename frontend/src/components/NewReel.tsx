import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { getCurrentEdit, startNewReel, videoUrl, type Job } from '../api/client'

interface Props {
  onNew: () => void
}

export function NewReel({ onNew }: Props) {
  const { t } = useTranslation()
  const [current, setCurrent] = useState<Job | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const attempt = async (action: () => Promise<void>) => {
    setBusy(true)
    setError(null)
    try {
      await action()
    } catch (err) {
      setError(err instanceof Error ? err.message : t('errors.upload'))
    } finally {
      setBusy(false)
    }
  }

  const ask = () =>
    attempt(async () => {
      const edit = await getCurrentEdit()
      if (edit) setCurrent(edit)
      else onNew()
    })

  const erase = () =>
    attempt(async () => {
      await startNewReel()
      setCurrent(null)
      onNew()
    })

  return (
    <div className="new-reel">
      {current ? (
        <div className="new-reel__warning" role="group" aria-label={t('newReel.start')}>
          <p>{t(current.status === 'done' ? 'newReel.warning' : 'newReel.warningUnfinished')}</p>
          <div className="new-reel__actions">
            {current.status === 'done' && (
              <a className="button" href={videoUrl(current.id)} download>
                {t('result.download')}
              </a>
            )}
            <button type="button" className="button button--danger" disabled={busy} onClick={erase}>
              {t('newReel.erase')}
            </button>
            <button
              type="button"
              className="button button--ghost"
              disabled={busy}
              onClick={() => setCurrent(null)}
            >
              {t('newReel.cancel')}
            </button>
          </div>
        </div>
      ) : (
        <button type="button" className="button button--ghost" disabled={busy} onClick={ask}>
          {t('newReel.start')}
        </button>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </div>
  )
}
