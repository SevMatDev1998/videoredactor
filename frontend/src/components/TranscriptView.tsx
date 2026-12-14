import { downloadUrl, type Job } from '../api/client'
import { formatTime } from '../format'
import { isNamedLanguage } from '../languages'
import { useTranslation } from 'react-i18next'

const SPEAKER_COLORS = 6

export function TranscriptView({ job }: { job: Job }) {
  const { t } = useTranslation()
  const translated = job.segments.some((segment) => segment.translation)
  return (
    <section className="transcript">
      <header className="transcript__header">
        {job.detected_language && (
          <span>
            {t('transcribe.detected', {
              language: isNamedLanguage(job.detected_language)
                ? t(`languages.${job.detected_language}`)
                : job.detected_language,
            })}
          </span>
        )}
        <div className="transcript__downloads">
          <a className="button button--ghost" href={downloadUrl(job.id, 'txt')} download>
            {t('transcribe.downloadTxt')}
          </a>
          <a className="button button--ghost" href={downloadUrl(job.id, 'srt')} download>
            {t('transcribe.downloadSrt')}
          </a>
          {translated && (
            <>
              <a className="button button--ghost" href={downloadUrl(job.id, 'txt', true)} download>
                {t('transcribe.originalTxt')}
              </a>
              <a className="button button--ghost" href={downloadUrl(job.id, 'srt', true)} download>
                {t('transcribe.originalSrt')}
              </a>
            </>
          )}
        </div>
      </header>
      {job.segments.length === 0 ? (
        <p className="transcript__empty">{t('transcribe.empty')}</p>
      ) : (
        <ol className="transcript__list">
          {job.segments.map((segment) => (
            <li key={`${segment.start}-${segment.end}`}>
              <time>{formatTime(segment.start)}</time>
              <p>
                {segment.speaker != null && (
                  <span className="speaker" data-speaker={(segment.speaker - 1) % SPEAKER_COLORS}>
                    {t('transcribe.speaker', { speaker: segment.speaker })}
                  </span>
                )}
                {segment.translation ?? segment.text}
                {segment.translation && <span className="original">{segment.text}</span>}
              </p>
            </li>
          ))}
        </ol>
      )}
    </section>
  )
}
