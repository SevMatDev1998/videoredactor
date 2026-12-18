import { useEffect, useMemo, useState } from 'react'
import { createVoiceover, voiceSampleUrl, type Voice } from '../api/client'
import { EMPTY_RANGE, readRange, type RangeText } from '../format'
import { useLaunch } from '../hooks/useLaunch'
import { useMusic } from '../hooks/useMusic'
import { VOICES } from '../voices'
import { MusicPicker } from './MusicPicker'
import { LaunchStatus } from './LaunchStatus'
import { RangePicker } from './RangePicker'
import { Step } from './Step'
import { YoutubeSource } from './YoutubeSource'
import { useTranslation } from 'react-i18next'

interface Props {
  pollIntervalMs?: number
}

export function VoiceoverMaker({ pollIntervalMs = 2000 }: Props) {
  const { t } = useTranslation()
  const [background, setBackground] = useState<File | null>(null)
  const [pieceText, setPieceText] = useState<RangeText>(EMPTY_RANGE)
  const [source, setSource] = useState<'sound' | 'text'>('sound')
  const [sound, setSound] = useState<File | null>(null)
  const [text, setText] = useState('')
  const [voice, setVoice] = useState<Voice>('kokoro-female')
  const [captions, setCaptions] = useState(false)
  const [loadingBackground, setLoadingBackground] = useState(false)
  const [loadingSound, setLoadingSound] = useState(false)
  const music = useMusic()
  const launch = useLaunch()
  const script = text.trim()
  const speech = source === 'sound' ? sound && { sound } : script && { text: script, voice }
  const moving = background?.type.startsWith('video/') ?? false
  const { range: piece } = readRange(moving ? pieceText : EMPTY_RANGE)
  const busy = launch.uploading
  const loading = loadingBackground || loadingSound

  const preview = useMemo(
    () => (background && moving ? URL.createObjectURL(background) : null),
    [background, moving],
  )

  useEffect(() => {
    if (preview) return () => URL.revokeObjectURL(preview)
  }, [preview])

  const chooseBackground = (file: File | null) => {
    setBackground(file)
    setPieceText(EMPTY_RANGE)
  }

  const submit = () => {
    if (background && speech && piece)
      void launch.launch(() => createVoiceover(background, speech, captions, music.choice, piece))
  }

  return (
    <section className="upload">
      <div className="steps">
        <Step
          icon="camera"
          title={t('voiceover.videoStep')}
          value={background?.name ?? t('voiceover.nothing')}
          open
        >
          <label className="dropzone">
            <span className="dropzone__title">
              {background ? background.name : t('voiceover.chooseImage')}
            </span>
            <span className="dropzone__hint">{t('voiceover.backgroundHint')}</span>
            <input
              className="visually-hidden"
              type="file"
              accept="image/jpeg,image/png,image/webp,video/*"
              aria-label={t('voiceover.imageInput')}
              disabled={busy}
              onChange={(event) => chooseBackground(event.target.files?.[0] ?? null)}
            />
          </label>
          <YoutubeSource
            mode="video"
            disabled={busy}
            onFile={chooseBackground}
            onBusyChange={setLoadingBackground}
            linkName={t('voiceover.backgroundLink')}
            pollIntervalMs={pollIntervalMs}
          />
          {moving && (
            <>
              <p className="status">{t('voiceover.pieceHint')}</p>
              <RangePicker
                src={preview}
                value={pieceText}
                disabled={busy}
                onChange={setPieceText}
              />
            </>
          )}
        </Step>

        <Step
          icon="voice"
          title={t('voiceover.soundStep')}
          value={
            source === 'sound' ? (sound?.name ?? t('voiceover.nothing')) : t(`voices.${voice}`)
          }
          open
        >
          <label className="field">
            <span>{t('voiceover.source')}</span>
            <select
              aria-label={t('voiceover.source')}
              value={source}
              disabled={busy}
              onChange={(event) => setSource(event.target.value as typeof source)}
            >
              <option value="sound">{t('voiceover.fromSound')}</option>
              <option value="text">{t('voiceover.fromText')}</option>
            </select>
          </label>

          {source === 'sound' ? (
            <>
              <label className="dropzone">
                <span className="dropzone__title">
                  {sound ? sound.name : t('voiceover.chooseSound')}
                </span>
                <span className="dropzone__hint">{t('voiceover.soundHint')}</span>
                <input
                  className="visually-hidden"
                  type="file"
                  accept="video/*,audio/*"
                  aria-label={t('voiceover.soundInput')}
                  disabled={busy}
                  onChange={(event) => setSound(event.target.files?.[0] ?? null)}
                />
              </label>
              <YoutubeSource
                mode="audio"
                disabled={busy}
                onFile={setSound}
                onBusyChange={setLoadingSound}
                linkName={t('voiceover.soundLink')}
                pollIntervalMs={pollIntervalMs}
              />
            </>
          ) : (
            <>
              <label className="field">
                <span>{t('voiceover.text')}</span>
                <textarea
                  className="voiceover__text"
                  rows={6}
                  value={text}
                  placeholder={t('voiceover.textPlaceholder')}
                  disabled={busy}
                  onChange={(event) => setText(event.target.value)}
                />
              </label>
              <label className="field">
                <span>{t('common.voice')}</span>
                <select
                  aria-label={t('common.voice')}
                  value={voice}
                  disabled={busy}
                  onChange={(event) => setVoice(event.target.value as Voice)}
                >
                  {VOICES.map((option) => (
                    <option key={option} value={option}>
                      {t(`voices.${option}`)}
                    </option>
                  ))}
                </select>
              </label>
              <audio
                key={voice}
                className="voiceover__sample"
                controls
                preload="none"
                src={voiceSampleUrl(voice)}
                aria-label={t('common.voiceSample')}
              />
            </>
          )}
        </Step>

        <Step
          icon="text"
          title={t('voiceover.captionsStep')}
          value={captions ? t('voiceover.captionsOn') : t('voiceover.captionsOff')}
          open
        >
          <label className="checkbox">
            <input
              type="checkbox"
              checked={captions}
              disabled={busy}
              onChange={(event) => setCaptions(event.target.checked)}
            />
            {t('voiceover.captions')}
          </label>
        </Step>

        <Step
          icon="music"
          title={t('voiceover.musicStep')}
          value={music.choice?.file.name ?? t('voiceover.noMusic')}
        >
          <MusicPicker music={music} disabled={busy} pollIntervalMs={pollIntervalMs} />
        </Step>
      </div>

      <button
        type="button"
        className="button"
        disabled={!background || !speech || !piece || !music.ready || busy || loading}
        onClick={submit}
      >
        {t('common.makeVideo')}
      </button>

      <LaunchStatus launch={launch} />
    </section>
  )
}
