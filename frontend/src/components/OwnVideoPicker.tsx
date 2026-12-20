import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import type { Job } from '../api/client'
import { JobProgress } from './JobProgress'

interface Props {
  job: Job | null
  uploading: boolean
  error: string | null
  place: Job['own_place']
  crossfade: boolean
  disabled: boolean
  onFile: (file: File) => void
  onRemove: () => void
  onPlaceChange: (place: Job['own_place']) => void
  onCrossfadeChange: (crossfade: boolean) => void
  children?: ReactNode
}

export function OwnVideoPicker({
  job,
  uploading,
  error,
  place,
  crossfade,
  disabled,
  onFile,
  onRemove,
  onPlaceChange,
  onCrossfadeChange,
  children,
}: Props) {
  const { t } = useTranslation()
  const ready = job?.status === 'done'
  const locked = disabled || uploading
  return (
    <>
      <p className="status">{t('own.hint')}</p>
      <div className="brand__logo">
        <label className={`button button--ghost editor__file${locked ? ' editor__file--busy' : ''}`}>
          {t(job ? 'own.change' : 'own.choose')}
          <input
            className="visually-hidden"
            type="file"
            accept="video/*,.mkv"
            disabled={locked}
            onChange={(event) => {
              const file = event.target.files?.[0]
              event.target.value = ''
              if (file) onFile(file)
            }}
          />
        </label>
        {job && (
          <button type="button" className="button button--ghost" disabled={locked} onClick={onRemove}>
            {t('own.remove')}
          </button>
        )}
      </div>
      {uploading && <p className="status">{t('own.loading')}</p>}
      {job && !ready && job.status !== 'failed' && <JobProgress job={job} />}
      {ready && <p className="youtube__title">{job.title}</p>}
      {ready && <div className="own__player">{children}</div>}
      {(error || job?.status === 'failed') && (
        <p className="error" role="alert">
          {error ?? job?.error}
        </p>
      )}
      {ready && (
        <>
          <label className="field">
            <span>{t('own.place')}</span>
            <select
              value={place}
              disabled={disabled}
              onChange={(event) => onPlaceChange(event.target.value as Job['own_place'])}
            >
              <option value="end">{t('own.end')}</option>
              <option value="start">{t('own.start')}</option>
            </select>
          </label>
          <label className="checkbox">
            <input
              type="checkbox"
              checked={crossfade}
              disabled={disabled}
              onChange={(event) => onCrossfadeChange(event.target.checked)}
            />
            {t('own.crossfade')}
          </label>
        </>
      )}
    </>
  )
}
