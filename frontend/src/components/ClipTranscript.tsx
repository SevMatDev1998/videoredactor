import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { Speech } from '../hooks/useSpeech'
import { heardShare, isHeard, wordEnd, wordStart } from '../sentences'

const CONTEXT_SECONDS = 8
const EDGE_SECONDS = 0.05
const MENU_WIDTH = 280

interface Props {
  speech: Speech
  duration: number | null
  start: number | undefined
  end: number | undefined
  snap: boolean
  disabled: boolean
  onSnapChange: (snap: boolean) => void
  onPick: (key: 'start' | 'end', seconds: number) => void
  onSeek: (seconds: number) => void
  context?: string
}

interface Picked {
  index: number
  left: number
  top: number
}

export function ClipTranscript({
  speech,
  duration,
  start,
  end,
  snap,
  disabled,
  onSnapChange,
  onPick,
  onSeek,
  context,
}: Props) {
  const { t } = useTranslation()
  const [picked, setPicked] = useState<Picked | null>(null)
  const box = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!picked) return
    const close = () => setPicked(null)
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') close()
    }
    const closeOutside = (event: PointerEvent) => {
      const target = event.target as Element | null
      if (!target?.closest('.clip-text__menu, .clip-text__word')) close()
    }
    document.addEventListener('keydown', closeOnEscape)
    document.addEventListener('pointerdown', closeOutside)
    return () => {
      document.removeEventListener('keydown', closeOnEscape)
      document.removeEventListener('pointerdown', closeOutside)
    }
  }, [picked])
  const { words, heard } = speech
  const chosen = start !== undefined && end !== undefined
  const ready = chosen && isHeard(heard, start, end)
  const shown = ready
    ? words
        .map((word, index) => ({ word, index }))
        .filter(({ word }) => word.end >= start - CONTEXT_SECONDS && word.start <= end + CONTEXT_SECONDS)
    : []

  const pick = (key: 'start' | 'end', index: number) => {
    onPick(key, key === 'start' ? wordStart(words, index) : wordEnd(words, index))
    setPicked(null)
  }

  const open = (index: number, button: HTMLElement) => {
    const word = words[index]
    if (word) onSeek(word.start)
    if (picked?.index === index) {
      setPicked(null)
      return
    }
    const outer = box.current?.getBoundingClientRect()
    const place = button.getBoundingClientRect()
    setPicked({
      index,
      left: Math.max(0, Math.min(place.left - (outer?.left ?? 0), (outer?.width ?? 0) - MENU_WIDTH)),
      top: place.bottom - (outer?.top ?? 0),
    })
  }

  const chosenWord = picked ? words[picked.index] : undefined

  return (
    <div className="clip-text" ref={box}>
      <label className="checkbox">
        <input
          type="checkbox"
          aria-label={context && `${t('speech.snap')} (${context})`}
          checked={snap}
          disabled={disabled}
          onChange={(event) => onSnapChange(event.target.checked)}
        />
        {t('speech.snap')}
      </label>
      {speech.working && duration && (
        <p className="status">
          {t('speech.hearing', { percent: Math.floor(heardShare(heard, duration) * 100) })}
        </p>
      )}
      {speech.error && (
        <p className="error" role="alert">
          {speech.error}
        </p>
      )}
      {chosen && !ready && !speech.error && <p className="status">{t('speech.waiting')}</p>}
      {shown.length > 0 && (
        <p
          className="clip-text__words"
          aria-label={context ? `${t('speech.label')} (${context})` : t('speech.label')}
          onScroll={() => setPicked(null)}
        >
          {shown.map(({ word, index }) => {
            const inside = start !== undefined && end !== undefined &&
              word.start >= start - EDGE_SECONDS && word.end <= end + EDGE_SECONDS
            return (
              <span key={index} className="clip-text__item">
                <button
                  type="button"
                  className={`clip-text__word${inside ? ' clip-text__word--inside' : ''}`}
                  disabled={disabled}
                  onClick={(event) => open(index, event.currentTarget)}
                >
                  {word.text.trim()}
                </button>{' '}
              </span>
            )
          })}
        </p>
      )}
      {picked && chosenWord && (
        <div
          className="clip-text__menu"
          role="dialog"
          aria-label={chosenWord.text.trim()}
          style={{ left: picked.left, top: picked.top }}
        >
          <button
            type="button"
            className="button button--ghost"
            onClick={() => pick('start', picked.index)}
          >
            {t('speech.from')}
          </button>
          <button
            type="button"
            className="button button--ghost"
            onClick={() => pick('end', picked.index)}
          >
            {t('speech.to')}
          </button>
        </div>
      )}
    </div>
  )
}
