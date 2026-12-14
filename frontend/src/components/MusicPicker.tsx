import type { MusicChoice } from '../api/client'
import { useTranslation } from 'react-i18next'

export const DEFAULT_MUSIC_VOLUME = 0.15

interface Props {
  music: MusicChoice | null
  disabled: boolean
  onChange: (music: MusicChoice | null) => void
}

export function MusicPicker({ music, disabled, onChange }: Props) {
  const { t } = useTranslation()
  const percent = Math.round((music?.volume ?? DEFAULT_MUSIC_VOLUME) * 100)

  return (
    <div className="music">
      <label className="field">
        <span>{t('music.label')}</span>
        <input
          type="file"
          accept="audio/*"
          aria-label={t('music.input')}
          disabled={disabled}
          onChange={(event) => {
            const file = event.target.files?.[0]
            onChange(file ? { file, volume: music?.volume ?? DEFAULT_MUSIC_VOLUME } : null)
          }}
        />
      </label>
      {music && (
        <div className="music__controls">
          <label className="field music__volume">
            <span>{t('music.volume', { percent })}</span>
            <input
              type="range"
              min={0}
              max={100}
              step={5}
              value={percent}
              aria-label={t('music.volumeInput')}
              disabled={disabled}
              onChange={(event) => onChange({ ...music, volume: Number(event.target.value) / 100 })}
            />
          </label>
          <button
            type="button"
            className="button button--ghost"
            disabled={disabled}
            onClick={() => onChange(null)}
          >
            {t('music.remove')}
          </button>
        </div>
      )}
    </div>
  )
}
