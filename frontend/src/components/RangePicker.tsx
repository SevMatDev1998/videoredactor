import { useCallback, useRef, useState, type ReactNode } from 'react'
import { formatClock, readRange, type RangeText } from '../format'
import { PlayerControls } from './PlayerControls'
import { useTranslation } from 'react-i18next'

interface Props {
  src: string | null
  value: RangeText
  disabled: boolean
  audio?: boolean
  children?: ReactNode
  framing?: boolean
  context?: string
  adjust?: (value: RangeText, key: keyof RangeText) => RangeText
  onChange: (value: RangeText) => void
  onVideo?: (video: HTMLVideoElement) => void
}

export function RangePicker({
  src,
  value,
  disabled,
  audio = false,
  children,
  framing = false,
  context,
  adjust = (value) => value,
  onChange,
  onVideo,
}: Props) {
  const { t } = useTranslation()
  const player = useRef<HTMLMediaElement>(null)
  const [video, setVideo] = useState<HTMLVideoElement | null>(null)
  const attachVideo = useCallback((element: HTMLVideoElement | null) => {
    player.current = element
    setVideo(element)
  }, [])
  const { range, problem } = readRange(value)

  const takeWhole = () => {
    const duration = player.current?.duration
    if (duration && Number.isFinite(duration)) {
      onChange({ start: formatClock(0), end: formatClock(duration) })
    }
  }

  const take = (key: keyof RangeText) => {
    if (player.current) {
      onChange(adjust({ ...value, [key]: formatClock(player.current.currentTime) }, key))
    }
  }

  return (
    <>
      {src && audio && (
        <audio
          ref={(element) => {
            player.current = element
          }}
          className="voiceover__sample"
          controls
          src={src}
          aria-label={t('music.player')}
        />
      )}
      {src && !audio && (
        <div className="clip__stage">
          <video
            ref={attachVideo}
            className="clip__player"
            controls={!framing}
            src={src}
            aria-label={context ?? t('common.sourceVideo')}
            onLoadedMetadata={(event) => onVideo?.(event.currentTarget)}
          />
          {children}
        </div>
      )}
      {src && framing && video && <PlayerControls video={video} />}

      <div className="clip__range">
        <label className="field">
          <span>{t('range.start')}</span>
          <input
            aria-label={context && `${t('range.start')} (${context})`}
            value={value.start}
            placeholder={t('range.startPlaceholder')}
            inputMode="decimal"
            disabled={disabled}
            onChange={(event) => onChange({ ...value, start: event.target.value })}
            onBlur={() => onChange(adjust(value, 'start'))}
          />
        </label>
        <button
          type="button"
          className="button button--ghost"
          disabled={!src || disabled}
          onClick={() => take('start')}
        >
          {t('range.startHere')}
        </button>
        <label className="field">
          <span>{t('range.end')}</span>
          <input
            aria-label={context && `${t('range.end')} (${context})`}
            value={value.end}
            placeholder={t('range.endPlaceholder')}
            inputMode="decimal"
            disabled={disabled}
            onChange={(event) => onChange({ ...value, end: event.target.value })}
            onBlur={() => onChange(adjust(value, 'end'))}
          />
        </label>
        <button
          type="button"
          className="button button--ghost"
          disabled={!src || disabled}
          onClick={() => take('end')}
        >
          {t('range.endHere')}
        </button>
        <button
          type="button"
          className="button button--ghost"
          disabled={!src || disabled}
          onClick={takeWhole}
        >
          {audio ? t('music.whole') : t('range.whole')}
        </button>
      </div>

      {problem && <p className="error">{problem}</p>}
      {range?.start !== undefined && range.end !== undefined && (
        <p className="status">
          {t(audio ? 'music.length' : 'range.length', {
            seconds: Math.round((range.end - range.start) * 10) / 10,
          })}
        </p>
      )}
    </>
  )
}
