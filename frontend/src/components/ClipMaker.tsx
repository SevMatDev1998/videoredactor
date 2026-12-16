import { useEffect, useState } from 'react'
import { createClip, videoUrl, type Job, type TargetLanguage } from '../api/client'
import { useLaunch } from '../hooks/useLaunch'
import { useMusic } from '../hooks/useMusic'
import { TranslationSelect } from './TranslationSelect'
import { MusicPicker } from './MusicPicker'
import { EMPTY_RANGE, readRange, type RangeText } from '../format'
import { RangePicker } from './RangePicker'
import { LaunchStatus } from './LaunchStatus'
import { YoutubeSource } from './YoutubeSource'
import { useTranslation } from 'react-i18next'

interface Props {
  pollIntervalMs?: number
  downloaded?: Job | null
}

interface Source {
  video: File | Job
  name: string
  url: string
}

function fromDownload(job: Job | null | undefined, fallback: string): Source | null {
  return job ? { video: job, name: job.title ?? fallback, url: videoUrl(job.id) } : null
}

export function ClipMaker({ pollIntervalMs = 2000, downloaded }: Props) {
  const { t } = useTranslation()
  const [video, setVideo] = useState<Source | null>(() =>
    fromDownload(downloaded, t('clip.linkedVideo')),
  )
  const [rangeText, setRangeText] = useState<RangeText>(EMPTY_RANGE)
  const [translateTo, setTranslateTo] = useState<TargetLanguage | null>(null)
  const music = useMusic()
  const launch = useLaunch()

  useEffect(() => {
    if (!(video?.video instanceof File)) return
    return () => URL.revokeObjectURL(video.url)
  }, [video])

  const { range } = readRange(rangeText)
  const start = range?.start
  const end = range?.end
  const ready = video !== null && start !== undefined && end !== undefined

  const chooseVideo = (file: File | null) => {
    setVideo(file ? { video: file, name: file.name, url: URL.createObjectURL(file) } : null)
  }

  const submit = () => {
    if (video && start !== undefined && end !== undefined) {
      void launch.launch(() => createClip(video.video, start, end, translateTo, music.choice))
    }
  }

  return (
    <section className="upload">
      <label className="dropzone">
        <span className="dropzone__title">{video ? video.name : t('common.chooseVideo')}</span>
        <span className="dropzone__hint">{t('clip.hint')}</span>
        <input
          className="visually-hidden"
          type="file"
          accept="video/*"
          aria-label={t('clip.input')}
          disabled={launch.uploading}
          onChange={(event) => chooseVideo(event.target.files?.[0] ?? null)}
        />
      </label>
      <YoutubeSource
        mode="video"
        disabled={launch.uploading}
        onFile={chooseVideo}
        pollIntervalMs={pollIntervalMs}
      />

      <RangePicker
        src={video?.url ?? null}
        value={rangeText}
        disabled={launch.uploading}
        onChange={setRangeText}
      />

      <TranslationSelect
        label={t('common.subtitles')}
        noneLabel={t('common.asInVideo')}
        value={translateTo}
        disabled={launch.uploading}
        onChange={setTranslateTo}
      />

      <MusicPicker music={music} disabled={launch.uploading} pollIntervalMs={pollIntervalMs} />

      <button
        type="button"
        className="button"
        disabled={!ready || !music.ready || launch.uploading}
        onClick={submit}
      >
        {t('common.makeClip')}
      </button>

      <LaunchStatus launch={launch} />
    </section>
  )
}
