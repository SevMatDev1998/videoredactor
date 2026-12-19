import { useRef, type ReactNode } from 'react'
import { formatClock, readRange, type RangeText } from '../format'
import { useTranslation } from 'react-i18next'

interface Props {
  src: string | null
  value: RangeText
  disabled: boolean
  audio?: boolean
  children?: ReactNode
  onChange: (value: RangeText) => void
  onVideo?: (video: HTMLVideoElement) => void
}

export function RangePicker({
  src,
  value,
  disabled,
  audio = false,
  children,
  onChange,
  onVideo,
}: Props) {
  const { t } = useTranslation()
  const player = useRef<HTMLMediaElement>(null)
  const { range, problem } = readRange(value)

  const takeWhole = () => {
    const duration = player.current?.duration
    if (duration && Number.isFinite(duration)) {
      onChange({ start: formatClock(0), end: formatClock(duration) })
    }
  }

  const take = (key: keyof RangeText) => {
    if (player.current) onChange({ ...value, [key]: formatClock(player.current.currentTime) })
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
            ref={(element) => {
              player.current = element
            }}
            className="clip__player"
            controls
            src={src}
            aria-label={t('common.sourceVideo')}
            onLoadedMetadata={(event) => onVideo?.(event.currentTarget)}
          />
          {children}
        </div>
      )}

      <div className="clip__range">
        <label className="field">
          <span>{t('range.start')}</span>
          <input
            value={value.start}
            placeholder={t('range.startPlaceholder')}
            inputMode="decimal"
            disabled={disabled}
            onChange={(event) => onChange({ ...value, start: event.target.value })}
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
            value={value.end}
            placeholder={t('range.endPlaceholder')}
            inputMode="decimal"
            disabled={disabled}
            onChange={(event) => onChange({ ...value, end: event.target.value })}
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
