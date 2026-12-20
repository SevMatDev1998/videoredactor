import { useEffect, useReducer, useRef, type KeyboardEvent, type PointerEvent } from 'react'
import { useTranslation } from 'react-i18next'
import type { Rect } from '../api/client'
import { moveBox, resizeBox, type Size } from '../framing'

const KEY_STEP = 0.01
const KEY_MOVES: Record<string, [number, number]> = {
  ArrowLeft: [-KEY_STEP, 0],
  ArrowRight: [KEY_STEP, 0],
  ArrowUp: [0, -KEY_STEP],
  ArrowDown: [0, KEY_STEP],
}

interface Props {
  video: HTMLVideoElement
  size: Size
  box: Rect
  area: number
  disabled: boolean
  onChange: (box: Rect) => void
}

interface Grab {
  x: number
  y: number
  box: Rect
  resize: boolean
}

export function CropBox({ video, size, box, area, disabled, onChange }: Props) {
  const { t } = useTranslation()
  const [, refresh] = useReducer((count: number) => count + 1, 0)
  const grab = useRef<Grab | null>(null)

  useEffect(() => {
    if (typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(refresh)
    observer.observe(video)
    return () => observer.disconnect()
  }, [video])

  const scale = Math.min(video.clientWidth / size.width, video.clientHeight / size.height) || 0
  const width = size.width * scale
  const height = size.height * scale
  const place = {
    left: video.offsetLeft + (video.clientWidth - width) / 2,
    top: video.offsetTop + (video.clientHeight - height) / 2,
    width,
    height,
  }

  const start = (event: PointerEvent<HTMLElement>, resize: boolean) => {
    if (disabled) return
    event.stopPropagation()
    event.currentTarget.setPointerCapture?.(event.pointerId)
    grab.current = { x: event.clientX, y: event.clientY, box, resize }
  }

  const drag = (event: PointerEvent<HTMLElement>) => {
    const held = grab.current
    if (!held || !width || !height) return
    const dx = (event.clientX - held.x) / width
    const dy = (event.clientY - held.y) / height
    onChange(
      held.resize ? resizeBox(held.box, size, held.box.w + 2 * dx, area) : moveBox(held.box, dx, dy),
    )
  }

  const release = () => {
    grab.current = null
  }

  const nudge = (event: KeyboardEvent<HTMLElement>) => {
    const move = KEY_MOVES[event.key]
    if (!move || disabled) return
    event.preventDefault()
    onChange(moveBox(box, ...move))
  }

  return (
    <div className="crop" style={place}>
      <div
        className={`crop__box${disabled ? ' crop__box--locked' : ''}`}
        role="group"
        aria-label={t('frame.box')}
        tabIndex={0}
        style={{
          left: `${box.x * 100}%`,
          top: `${box.y * 100}%`,
          width: `${box.w * 100}%`,
          height: `${box.h * 100}%`,
        }}
        onPointerDown={(event) => start(event, false)}
        onPointerMove={drag}
        onPointerUp={release}
        onPointerCancel={release}
        onKeyDown={nudge}
      >
        <span
          className="crop__handle"
          role="button"
          aria-label={t('frame.resize')}
          onPointerDown={(event) => start(event, true)}
          onPointerMove={drag}
          onPointerUp={release}
          onPointerCancel={release}
        />
      </div>
    </div>
  )
}
