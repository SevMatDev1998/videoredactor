import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { Heading } from '../api/client'
import { loadBrandFont, paintBrand, type BrandLook } from '../brand'
import { loadHeadingFont, paintHeading, type HeadingRoom } from '../heading'

const PLACES: Heading['place'][] = ['bar', 'top', 'center']
const BARS: Heading['bar'][] = ['dark', 'blur']
const FULL_HEIGHT = 1920
const SIZES: Heading['size'][] = ['small', 'medium', 'large']
const COLORS: Heading['color'][] = ['white', 'yellow']
const FIRST_SECONDS = 3
const MAX_LENGTH = 120

export interface BrandLayer {
  look: BrandLook
  logo: ImageBitmap | null
}

interface Props {
  look: Heading
  room: HeadingRoom
  brand: BrandLayer | null
  fit: boolean
  band: number
  videoSrc: string
  disabled: boolean
  onChange: (change: Partial<Heading>) => void
}

export function HeadingPicker({
  look,
  room,
  brand,
  fit,
  band,
  videoSrc,
  disabled,
  onChange,
}: Props) {
  const { t } = useTranslation()
  const canvas = useRef<HTMLCanvasElement>(null)
  const brandCanvas = useRef<HTMLCanvasElement>(null)
  const filled = Boolean(look.text.trim())
  const height = look.offset ?? (look.place === 'top' ? 0 : 0.5)
  const [secondsText, setSecondsText] = useState(String(look.seconds ?? FIRST_SECONDS))

  useEffect(() => {
    if (!filled) return
    let cancelled = false
    const paint = () => {
      if (!cancelled && canvas.current) paintHeading(canvas.current, look, room)
    }
    loadHeadingFont(look.text).then(paint, paint)
    return () => {
      cancelled = true
    }
  }, [filled, look, room])

  useEffect(() => {
    if (!filled || !brand) return
    let cancelled = false
    const paint = () => {
      if (!cancelled && brandCanvas.current) {
        paintBrand(brandCanvas.current, brand.look, brand.logo, band)
      }
    }
    loadBrandFont(brand.look.name).then(paint, paint)
    return () => {
      cancelled = true
    }
  }, [filled, brand, band])

  return (
    <div className="brand">
      <div className="brand__settings">
        <label className="field">
          <span>{t('heading.text')}</span>
          <textarea
            className="voiceover__text"
            rows={2}
            maxLength={MAX_LENGTH}
            value={look.text}
            disabled={disabled}
            onChange={(event) => onChange({ text: event.target.value })}
          />
        </label>
        <p className="status">{t('heading.textHint')}</p>
        {filled && (
          <>
            <label className="field">
              <span>{t('heading.place')}</span>
              <select
                value={look.place}
                disabled={disabled}
                onChange={(event) =>
                  onChange({ place: event.target.value as Heading['place'], offset: null })
                }
              >
                {PLACES.map((place) => (
                  <option key={place} value={place}>
                    {t(`heading.places.${place}`)}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              <span>{t('heading.size')}</span>
              <select
                value={look.size}
                disabled={disabled}
                onChange={(event) => onChange({ size: event.target.value as Heading['size'] })}
              >
                {SIZES.map((size) => (
                  <option key={size} value={size}>
                    {t(`heading.sizes.${size}`)}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              <span>{t('heading.color')}</span>
              <select
                value={look.color}
                disabled={disabled}
                onChange={(event) => onChange({ color: event.target.value as Heading['color'] })}
              >
                {COLORS.map((color) => (
                  <option key={color} value={color}>
                    {t(`heading.colors.${color}`)}
                  </option>
                ))}
              </select>
            </label>
            <label className="checkbox">
              <input
                type="checkbox"
                checked={look.box}
                disabled={disabled}
                onChange={(event) => onChange({ box: event.target.checked })}
              />
              {t('heading.box')}
            </label>
            {look.place === 'bar' ? (
              <label className="field">
                <span>{t('heading.barStyle')}</span>
                <select
                  value={look.bar}
                  disabled={disabled}
                  onChange={(event) => onChange({ bar: event.target.value as Heading['bar'] })}
                >
                  {BARS.map((bar) => (
                    <option key={bar} value={bar}>
                      {t(`heading.bars.${bar}`)}
                    </option>
                  ))}
                </select>
              </label>
            ) : (
              <label className="field brand__slider">
                <span>{t('heading.height', { percent: Math.round(height * 100) })}</span>
                <input
                  type="range"
                  aria-label={t('heading.heightInput')}
                  min={0}
                  max={100}
                  value={Math.round(height * 100)}
                  disabled={disabled}
                  onChange={(event) => onChange({ offset: Number(event.target.value) / 100 })}
                />
              </label>
            )}
            {look.place !== 'bar' && (
            <label className="field">
              <span>{t('heading.time')}</span>
              <select
                value={look.seconds ? 'first' : 'whole'}
                disabled={disabled}
                onChange={(event) => {
                  setSecondsText(String(FIRST_SECONDS))
                  onChange({ seconds: event.target.value === 'first' ? FIRST_SECONDS : null })
                }}
              >
                <option value="whole">{t('heading.whole')}</option>
                <option value="first">{t('heading.first')}</option>
              </select>
            </label>
            )}
            {look.place !== 'bar' && look.seconds && (
              <label className="field">
                <span>{t('heading.seconds')}</span>
                <input
                  type="number"
                  min={0.5}
                  step={0.5}
                  value={secondsText}
                  disabled={disabled}
                  onChange={(event) => {
                    setSecondsText(event.target.value)
                    const seconds = Number(event.target.value)
                    if (seconds > 0) onChange({ seconds })
                  }}
                />
              </label>
            )}
          </>
        )}
      </div>
      {filled && (
        <div className="brand__preview" role="img" aria-label={t('heading.preview')}>
          {band > 0 && look.bar === 'blur' && (
            <video
              className="brand__video--cover brand__video--blur"
              src={videoSrc}
              muted
              playsInline
              preload="metadata"
            />
          )}
          <video
            className={fit ? undefined : 'brand__video--cover'}
            style={
              band > 0
                ? { top: `${(band / FULL_HEIGHT) * 100}%`, height: `${100 - (band / FULL_HEIGHT) * 100}%` }
                : undefined
            }
            src={videoSrc}
            muted
            playsInline
            preload="metadata"
          />
          {brand && <canvas ref={brandCanvas} />}
          <canvas ref={canvas} />
        </div>
      )}
    </div>
  )
}
