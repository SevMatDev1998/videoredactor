import { useTranslation } from 'react-i18next'
import type { Music } from '../hooks/useMusic'
import { RangePicker } from './RangePicker'
import { YoutubeSource } from './YoutubeSource'

interface Props {
  music: Music
  disabled: boolean
  pollIntervalMs?: number
}

export function MusicPicker({ music, disabled, pollIntervalMs }: Props) {
  const { t } = useTranslation()
  const { track, volume, piece, choose, setVolume, setPiece, setLoading } = music
  const percent = Math.round(volume * 100)

  return (
    <div className="music">
      <label className="field">
        <span>{t('music.label')}</span>
        <input
          type="file"
          accept="audio/*"
          aria-label={t('music.input')}
          disabled={disabled}
          onChange={(event) => choose(event.target.files?.[0] ?? null)}
        />
      </label>
      <YoutubeSource
        mode="audio"
        linkName={t('music.link')}
        loadName={t('music.load')}
        disabled={disabled}
        onFile={choose}
        onBusyChange={setLoading}
        pollIntervalMs={pollIntervalMs}
      />
      {track && (
        <>
          <p className="youtube__title">{track.file.name}</p>
          <div className="music__piece" role="group" aria-label={t('music.piece')}>
            <RangePicker
              audio
              src={track.url}
              value={piece}
              disabled={disabled}
              onChange={setPiece}
            />
          </div>
          <p className="status">{t('music.pieceHint')}</p>
          <div className="music__controls">
            <label className="field music__volume">
              <span>{t('music.volume', { percent })}</span>
              <input
                type="range"
                min={0}
                max={100}
                step={1}
                value={percent}
                aria-label={t('music.volumeInput')}
                disabled={disabled}
                onChange={(event) => setVolume(Number(event.target.value) / 100)}
              />
            </label>
            <button
              type="button"
              className="button button--ghost"
              disabled={disabled}
              onClick={() => choose(null)}
            >
              {t('music.remove')}
            </button>
          </div>
        </>
      )}
    </div>
  )
}
