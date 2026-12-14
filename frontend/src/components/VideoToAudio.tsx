import { useEffect, useState } from 'react'
import { EMPTY_RANGE, readRange, type RangeText } from '../format'
import { RangePicker } from './RangePicker'
import { YoutubeSource } from './YoutubeSource'
import { useTranslation } from 'react-i18next'

interface Props {
  onUseAudio: (audio: File) => void
  pollIntervalMs?: number
}

export function VideoToAudio({ onUseAudio, pollIntervalMs = 2000 }: Props) {
  const { t } = useTranslation()
  const [video, setVideo] = useState<{ file: File; url: string } | null>(null)
  const [rangeText, setRangeText] = useState<RangeText>(EMPTY_RANGE)
  const [progress, setProgress] = useState<number | null>(null)
  const [result, setResult] = useState<{ audio: File; url: string } | null>(null)
  const [error, setError] = useState<string | null>(null)
  const working = progress !== null && result === null && error === null

  const { range } = readRange(rangeText)

  useEffect(() => {
    if (!video) return
    return () => URL.revokeObjectURL(video.url)
  }, [video])

  useEffect(() => {
    if (!result) return
    return () => URL.revokeObjectURL(result.url)
  }, [result])

  const chooseVideo = (file: File | null) => {
    setVideo(file ? { file, url: URL.createObjectURL(file) } : null)
    setResult(null)
    setProgress(null)
    setError(null)
  }

  const extract = async () => {
    if (!video || !range) return
    setError(null)
    setResult(null)
    setProgress(0)
    try {
      const { extractAudio } = await import('../audio/extractAudio')
      const audio = await extractAudio(video.file, setProgress, range)
      setResult({ audio, url: URL.createObjectURL(audio) })
    } catch (err) {
      setError(err instanceof Error ? err.message : t('errors.cannotExtract'))
    }
  }

  return (
    <section className="upload">
      <label className="dropzone">
        <span className="dropzone__title">{video ? video.file.name : t('common.chooseVideo')}</span>
        <span className="dropzone__hint">{t('audio.hint')}</span>
        <input
          className="visually-hidden"
          type="file"
          accept="video/*"
          aria-label={t('audio.input')}
          disabled={working}
          onChange={(event) => chooseVideo(event.target.files?.[0] ?? null)}
        />
      </label>
      <YoutubeSource
        mode="video"
        disabled={working}
        onFile={chooseVideo}
        pollIntervalMs={pollIntervalMs}
      />

      <RangePicker
        src={video?.url ?? null}
        value={rangeText}
        disabled={working}
        onChange={setRangeText}
      />

      <button
        type="button"
        className="button"
        disabled={!video || !range || working}
        onClick={extract}
      >
        {t('audio.extract')}
      </button>

      {working && (
        <div className="progress">
          <div className="progress__label">
            <span>{t('audio.extracting')}</span>
            <span>{Math.round((progress ?? 0) * 100)}%</span>
          </div>
          <progress max={100} value={Math.round((progress ?? 0) * 100)} />
        </div>
      )}

      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}

      {result && (
        <div className="result-actions">
          <a className="button button--ghost" href={result.url} download={result.audio.name}>
            {t('audio.download', { name: result.audio.name })}
          </a>
          <button type="button" className="button" onClick={() => onUseAudio(result.audio)}>
            {t('audio.recognize')}
          </button>
        </div>
      )}
    </section>
  )
}
