import { useEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import type { Brand } from '../api/client'
import { loadBrandFont, paintBrand } from '../brand'
import type { BrandEditor } from '../hooks/useBrand'

interface Props {
  brand: BrandEditor
  shown: boolean
  videoSrc: string
  disabled: boolean
  onShownChange: (shown: boolean) => void
}

const PLACES: Brand['place'][] = [
  'top-left',
  'top',
  'top-right',
  'bottom-left',
  'bottom',
  'bottom-right',
]

export function BrandPicker({ brand, shown, videoSrc, disabled, onShownChange }: Props) {
  const { t } = useTranslation()
  const { look, logo, problem, filled, change, chooseLogo } = brand
  const canvas = useRef<HTMLCanvasElement>(null)
  const image = logo?.image ?? null
  const visible = filled && shown
  const locked = disabled || brand.loading

  useEffect(() => {
    if (!visible) return
    let cancelled = false
    const paint = () => {
      if (!cancelled && canvas.current) paintBrand(canvas.current, look, image)
    }
    loadBrandFont(look.name).then(paint, paint)
    return () => {
      cancelled = true
    }
  }, [visible, look, image])

  return (
    <div className="brand">
      <div className="brand__settings">
        {filled && (
          <label className="checkbox">
            <input
              type="checkbox"
              checked={shown}
              disabled={locked}
              onChange={(event) => onShownChange(event.target.checked)}
            />
            {t('brand.show')}
          </label>
        )}
        <label className="field">
          <span>{t('brand.name')}</span>
          <input
            className="brand__name"
            type="text"
            maxLength={40}
            placeholder="maxuplife"
            value={look.name}
            disabled={locked}
            onChange={(event) => {
              change({ name: event.target.value })
              onShownChange(true)
            }}
          />
        </label>
        <div className="brand__logo">
          <label
            className={`button button--ghost editor__file${locked ? ' editor__file--busy' : ''}`}
          >
            {t(logo ? 'brand.changeLogo' : 'brand.chooseLogo')}
            <input
              className="visually-hidden"
              type="file"
              accept="image/png,image/jpeg,image/webp"
              disabled={locked}
              onChange={(event) => {
                const file = event.target.files?.[0]
                event.target.value = ''
                if (!file) return
                void chooseLogo(file)
                onShownChange(true)
              }}
            />
          </label>
          {logo && (
            <button
              type="button"
              className="button button--ghost"
              disabled={locked}
              onClick={() => void chooseLogo(null)}
            >
              {t('brand.removeLogo')}
            </button>
          )}
        </div>
        {problem && (
          <p className="error" role="alert">
            {t(`brand.problems.${problem}`)}
          </p>
        )}
        {filled && (
          <>
            <label className="field">
              <span>{t('brand.place')}</span>
              <select
                value={look.place}
                disabled={locked}
                onChange={(event) => change({ place: event.target.value as Brand['place'] })}
              >
                {PLACES.map((place) => (
                  <option key={place} value={place}>
                    {t(`brand.places.${place}`)}
                  </option>
                ))}
              </select>
            </label>
            <label className="field brand__slider">
              <span>{t('brand.size')}</span>
              <input
                type="range"
                min={8}
                max={25}
                value={Math.round(look.size * 100)}
                disabled={locked}
                onChange={(event) => change({ size: Number(event.target.value) / 100 })}
              />
            </label>
            <label className="field brand__slider">
              <span>{t('brand.opacity', { percent: Math.round(look.opacity * 100) })}</span>
              <input
                type="range"
                min={20}
                max={100}
                value={Math.round(look.opacity * 100)}
                disabled={locked}
                onChange={(event) => change({ opacity: Number(event.target.value) / 100 })}
              />
            </label>
          </>
        )}
        <p className="status">{t('brand.hint')}</p>
      </div>
      {visible && (
        <div className="brand__preview" role="img" aria-label={t('brand.preview')}>
          <video src={videoSrc} muted playsInline preload="metadata" />
          <canvas ref={canvas} />
        </div>
      )}
    </div>
  )
}
