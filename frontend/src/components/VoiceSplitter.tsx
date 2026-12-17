import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { createSplit } from '../api/client'
import { useLaunch } from '../hooks/useLaunch'
import { LaunchStatus } from './LaunchStatus'
import { YoutubeSource } from './YoutubeSource'

interface Props {
  pollIntervalMs?: number
}

export function VoiceSplitter({ pollIntervalMs = 2000 }: Props) {
  const { t } = useTranslation()
  const [file, setFile] = useState<File | null>(null)
  const launch = useLaunch()

  return (
    <section className="upload">
      <label className="dropzone">
        <span className="dropzone__title">{file ? file.name : t('split.choose')}</span>
        <span className="dropzone__hint">{t('split.hint')}</span>
        <input
          className="visually-hidden"
          type="file"
          accept="video/*,audio/*"
          aria-label={t('split.input')}
          disabled={launch.uploading}
          onChange={(event) => setFile(event.target.files?.[0] ?? null)}
        />
      </label>
      <YoutubeSource
        mode="video"
        disabled={launch.uploading}
        onFile={setFile}
        pollIntervalMs={pollIntervalMs}
      />
      <button
        type="button"
        className="button"
        disabled={!file || launch.uploading}
        onClick={() => file && void launch.launch(() => createSplit(file))}
      >
        {t('split.submit')}
      </button>
      <LaunchStatus launch={launch} />
    </section>
  )
}
