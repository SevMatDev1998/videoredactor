import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { formatClock } from '../format'
import { seek } from '../player'

const EVENTS = ['timeupdate', 'play', 'pause', 'loadedmetadata', 'seeked'] as const

export function PlayerControls({ video }: { video: HTMLVideoElement }) {
  const { t } = useTranslation()
  const [, setTick] = useState(0)

  useEffect(() => {
    const refresh = () => setTick((tick) => tick + 1)
    EVENTS.forEach((name) => video.addEventListener(name, refresh))
    return () => EVENTS.forEach((name) => video.removeEventListener(name, refresh))
  }, [video])

  const duration = Number.isFinite(video.duration) ? video.duration : 0
  const playing = !video.paused
  return (
    <div className="player-controls">
      <button
        type="button"
        className="button button--ghost"
        onClick={() => (playing ? video.pause() : void video.play())}
      >
        {t(playing ? 'player.pause' : 'player.play')}
      </button>
      <input
        type="range"
        aria-label={t('player.time')}
        min={0}
        max={duration || 1}
        step={0.04}
        value={video.currentTime}
        onChange={(event) => seek(video, Number(event.target.value))}
      />
      <span className="player-controls__time">
        {formatClock(video.currentTime)} / {formatClock(duration)}
      </span>
    </div>
  )
}
