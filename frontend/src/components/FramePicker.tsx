import { useTranslation } from 'react-i18next'
import type { Frame, Rect } from '../api/client'
import { OUTPUT_WIDTH, ZOOM_LIMITS, sharperSize, sourceWidth, type Size } from '../framing'

const FRAMES: Frame[] = ['fit', 'fill', 'face', 'manual']

interface Props {
  area: number
  frame: Frame
  zoom: number
  crop: Rect | null
  size: Size | null
  bestHeight: number | null
  disabled: boolean
  onFrameChange: (frame: Frame) => void
  onZoomChange: (zoom: number) => void
}

export function FramePicker({
  area,
  frame,
  zoom,
  crop,
  size,
  bestHeight,
  disabled,
  onFrameChange,
  onZoomChange,
}: Props) {
  const { t } = useTranslation()
  const manual = frame === 'manual'
  const sharper = size && frame !== 'fit' ? sharperSize(size, bestHeight) : size
  const width = size && sharper ? sourceWidth(frame, zoom, crop, sharper, area) : null
  return (
    <>
      <label className="field">
        <span>{t('frame.label')}</span>
        <select
          aria-label={t('frame.label')}
          value={frame}
          disabled={disabled}
          onChange={(event) => onFrameChange(event.target.value as Frame)}
        >
          {FRAMES.map((option) => (
            <option key={option} value={option}>
              {t(`frame.${option}`)}
            </option>
          ))}
        </select>
      </label>
      {!manual && (
        <label className="field brand__slider">
          <span>{t('frame.zoom', { percent: Math.round(zoom * 100) })}</span>
          <input
            type="range"
            aria-label={t('frame.zoomInput')}
            min={ZOOM_LIMITS.min * 100}
            max={ZOOM_LIMITS.max * 100}
            step={5}
            value={Math.round(zoom * 100)}
            disabled={disabled}
            onChange={(event) => onZoomChange(Number(event.target.value) / 100)}
          />
        </label>
      )}
      {size && <p className="status">{t('frame.source', { width: size.width, height: size.height })}</p>}
      {size && sharper && sharper.height > size.height && (
        <p className="status">{t('frame.sharper', { height: sharper.height })}</p>
      )}
      {frame === 'face' && <p className="status">{t('frame.faceHint')}</p>}
      {manual && <p className="status">{t('frame.manualHint')}</p>}
      {width !== null && width < OUTPUT_WIDTH - 0.5 && (
        <p className="warning" role="status">
          {t('frame.blurry', { width: Math.round(width) })}
        </p>
      )}
    </>
  )
}
