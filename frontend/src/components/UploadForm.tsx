import { useState, type DragEvent, type FormEvent } from 'react'
import type { JobOptions } from '../api/client'
import { LanguageSelect } from './LanguageSelect'
import { TranslationSelect } from './TranslationSelect'
import { YoutubeSource } from './YoutubeSource'
import { useTranslation } from 'react-i18next'

interface Props {
  file: File | null
  options: JobOptions
  busy: boolean
  onFileChange: (file: File | null) => void
  onOptionsChange: (options: JobOptions) => void
  onSubmit: () => void
  pollIntervalMs?: number
}

export function UploadForm({
  file,
  options,
  busy,
  onFileChange,
  onOptionsChange,
  onSubmit,
  pollIntervalMs = 2000,
}: Props) {
  const { t } = useTranslation()
  const [dragging, setDragging] = useState(false)

  const handleDrop = (event: DragEvent<HTMLLabelElement>) => {
    event.preventDefault()
    setDragging(false)
    if (!busy) onFileChange(event.dataTransfer.files[0] ?? null)
  }

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    onSubmit()
  }

  return (
    <form className="upload" onSubmit={handleSubmit}>
      <label
        className={`dropzone${dragging ? ' dropzone--active' : ''}`}
        onDragOver={(event) => {
          event.preventDefault()
          setDragging(true)
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={handleDrop}
      >
        <span className="dropzone__title">{file ? file.name : t('transcribe.drop')}</span>
        <span className="dropzone__hint">{t('transcribe.formats')}</span>
        <input
          className="visually-hidden"
          type="file"
          accept="video/*,audio/*"
          aria-label={t('transcribe.file')}
          disabled={busy}
          onChange={(event) => onFileChange(event.target.files?.[0] ?? null)}
        />
      </label>
      <YoutubeSource
        mode="audio"
        disabled={busy}
        onFile={onFileChange}
        pollIntervalMs={pollIntervalMs}
      />

      <div className="upload__controls">
        <LanguageSelect
          value={options.language}
          disabled={busy}
          onChange={(language) => onOptionsChange({ ...options, language })}
        />
        <TranslationSelect
          label={t('transcribe.translation')}
          noneLabel={t('transcribe.noTranslation')}
          value={options.translate_to}
          disabled={busy}
          onChange={(translate_to) => onOptionsChange({ ...options, translate_to })}
        />
        <label className="checkbox">
          <input
            type="checkbox"
            checked={options.diarize}
            disabled={busy}
            onChange={(event) => onOptionsChange({ ...options, diarize: event.target.checked })}
          />
          <span>{t('transcribe.diarize')}</span>
        </label>
        <button type="submit" className="button" disabled={!file || busy}>
          {t('transcribe.submit')}
        </button>
      </div>
    </form>
  )
}
