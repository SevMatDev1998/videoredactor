import { useEffect, useState } from 'react'
import {
  createCleanup,
  createScan,
  type CleanMode,
  type Region,
  type TextReader,
} from '../api/client'
import { formatClock } from '../format'
import { useLaunch } from '../hooks/useLaunch'
import { useRenderJob } from '../hooks/useRenderJob'
import { CleanModeSelect } from './CleanModeSelect'
import { TextReaderSelect } from './TextReaderSelect'
import { pickReader } from '../textReaders'
import { JobProgress } from './JobProgress'
import { LaunchStatus } from './LaunchStatus'
import { YoutubeSource } from './YoutubeSource'
import type { TFunction } from 'i18next'
import { useTranslation } from 'react-i18next'

interface Props {
  pollIntervalMs?: number
  readers?: TextReader[]
}

function describe(region: Region, t: TFunction): string {
  const kind = t(region.kind === 'logo' ? 'cleanup.logo' : 'cleanup.text')
  const what = `${kind}${region.text ? ` "${region.text}"` : ''}`
  const when =
    region.kind === 'logo'
      ? t('cleanup.wholeVideo')
      : `${formatClock(region.start)} - ${formatClock(region.end)}`
  return `${what}, ${when}`
}

const percent = (share: number) => `${Math.round(share * 1000) / 10}%`

export function VideoCleaner({ pollIntervalMs = 2000, readers = [] }: Props) {
  const { t } = useTranslation()
  const [video, setVideo] = useState<{ file: File; url: string } | null>(null)
  const [skipped, setSkipped] = useState<Set<number>>(new Set())
  const [time, setTime] = useState(0)
  const [mode, setMode] = useState<CleanMode>('quality')
  const [reader, setReader] = useState<TextReader | null>(null)
  const textReader = pickReader(readers, reader)
  const search = useRenderJob(pollIntervalMs)
  const launch = useLaunch()
  const scanned = search.job?.status === 'done' ? search.job : null
  const regions = scanned?.regions ?? []
  const chosen = regions.filter((_, index) => !skipped.has(index))
  const busy = search.busy || launch.uploading

  useEffect(() => {
    if (!video) return
    return () => URL.revokeObjectURL(video.url)
  }, [video])

  const chooseVideo = (file: File | null) => {
    setVideo(file ? { file, url: URL.createObjectURL(file) } : null)
    setSkipped(new Set())
    search.reset()
  }

  const toggle = (index: number) => {
    const next = new Set(skipped)
    if (!next.delete(index)) next.add(index)
    setSkipped(next)
  }

  const scan = () => {
    if (!video) return
    setSkipped(new Set())
    void search.start(() => createScan(video.file, mode, textReader))
  }

  const wipe = () => {
    if (scanned) void launch.launch(() => createCleanup(scanned, chosen, mode))
  }

  return (
    <section className="upload">
      <label className="dropzone">
        <span className="dropzone__title">{video ? video.file.name : t('common.chooseVideo')}</span>
        <span className="dropzone__hint">{t('cleanup.hint')}</span>
        <input
          className="visually-hidden"
          type="file"
          accept="video/*"
          aria-label={t('cleanup.input')}
          disabled={busy}
          onChange={(event) => chooseVideo(event.target.files?.[0] ?? null)}
        />
      </label>
      <YoutubeSource
        mode="video"
        disabled={busy}
        onFile={chooseVideo}
        pollIntervalMs={pollIntervalMs}
      />

      {video && (
        <div className="cleanup__stage">
          <video
            className="cleanup__player"
            controls
            src={video.url}
            aria-label={t('common.sourceVideo')}
            onTimeUpdate={(event) => setTime(event.currentTarget.currentTime)}
          />
          {regions.flatMap((region, index) =>
            (region.parts.length ? region.parts : [region])
              .filter((area) => area.start <= time && time <= area.end)
              .map((area, part) => (
                <div
                  key={`${index}-${part}`}
                  data-testid="cleanup-mark"
                  className={`cleanup__mark${skipped.has(index) ? ' cleanup__mark--kept' : ''}`}
                  style={{
                    left: percent(area.x),
                    top: percent(area.y),
                    width: percent(area.w),
                    height: percent(area.h),
                  }}
                />
              )),
          )}
        </div>
      )}

      <CleanModeSelect value={mode} disabled={busy} onChange={setMode} />
      <TextReaderSelect readers={readers} value={textReader} disabled={busy} onChange={setReader} />

      <button type="button" className="button" disabled={!video || busy} onClick={scan}>
        {t('cleanup.find')}
      </button>

      {search.uploading && <p className="status">{t('common.uploadingVideo')}</p>}
      {search.job && !search.finished && <JobProgress job={search.job} />}
      {search.error && (
        <p className="error" role="alert">
          {search.error}
        </p>
      )}

      {scanned && regions.length === 0 && <p className="status">{t('cleanup.nothing')}</p>}
      {regions.length > 0 && (
        <>
          <fieldset className="cleanup__found">
            <legend>{t('cleanup.found')}</legend>
            {regions.map((region, index) => (
              <label key={index} className="checkbox">
                <input
                  type="checkbox"
                  checked={!skipped.has(index)}
                  disabled={busy}
                  onChange={() => toggle(index)}
                />
                {describe(region, t)}
              </label>
            ))}
          </fieldset>
          <button
            type="button"
            className="button"
            disabled={chosen.length === 0 || busy}
            onClick={wipe}
          >
            {t('cleanup.remove')}
          </button>
        </>
      )}

      <LaunchStatus launch={launch} />
    </section>
  )
}
