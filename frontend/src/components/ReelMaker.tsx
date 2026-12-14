import { useState } from 'react'
import { createReel, type TargetLanguage } from '../api/client'
import { useLaunch } from '../hooks/useLaunch'
import { TranslationSelect } from './TranslationSelect'
import { LaunchStatus } from './LaunchStatus'
import { YoutubeSource } from './YoutubeSource'
import { useTranslation } from 'react-i18next'

interface Props {
  pollIntervalMs?: number
}

export function ReelMaker({ pollIntervalMs = 2000 }: Props) {
  const { t } = useTranslation()
  const [video, setVideo] = useState<File | null>(null)
  const [image, setImage] = useState<File | null>(null)
  const [translateTo, setTranslateTo] = useState<TargetLanguage | null>(null)
  const launch = useLaunch()

  const submit = () => {
    if (video && image) void launch.launch(() => createReel(video, image, translateTo))
  }

  return (
    <section className="upload">
      <label className="dropzone">
        <span className="dropzone__title">{video ? video.name : t('common.chooseVideo')}</span>
        <span className="dropzone__hint">{t('reel.videoHint')}</span>
        <input
          className="visually-hidden"
          type="file"
          accept="video/*"
          aria-label={t('reel.videoInput')}
          disabled={launch.uploading}
          onChange={(event) => setVideo(event.target.files?.[0] ?? null)}
        />
      </label>
      <YoutubeSource
        mode="video"
        disabled={launch.uploading}
        onFile={setVideo}
        pollIntervalMs={pollIntervalMs}
      />

      <label className="dropzone">
        <span className="dropzone__title">{image ? image.name : t('reel.choosePhoto')}</span>
        <span className="dropzone__hint">{t('common.imageHint')}</span>
        <input
          className="visually-hidden"
          type="file"
          accept="image/jpeg,image/png,image/webp"
          aria-label={t('reel.photoInput')}
          disabled={launch.uploading}
          onChange={(event) => setImage(event.target.files?.[0] ?? null)}
        />
      </label>

      <TranslationSelect
        label={t('common.subtitles')}
        noneLabel={t('common.asInVideo')}
        value={translateTo}
        disabled={launch.uploading}
        onChange={setTranslateTo}
      />

      <button
        type="button"
        className="button"
        disabled={!video || !image || launch.uploading}
        onClick={submit}
      >
        {t('reel.submit')}
      </button>

      <LaunchStatus launch={launch} />
    </section>
  )
}
