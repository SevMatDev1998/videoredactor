import { useState } from 'react'
import { createVoiceover, voiceSampleUrl, type MusicChoice, type Voice } from '../api/client'
import { useLaunch } from '../hooks/useLaunch'
import { VOICES } from '../voices'
import { MusicPicker } from './MusicPicker'
import { LaunchStatus } from './LaunchStatus'
import { useTranslation } from 'react-i18next'

export function VoiceoverMaker() {
  const { t } = useTranslation()
  const [image, setImage] = useState<File | null>(null)
  const [text, setText] = useState('')
  const [voice, setVoice] = useState<Voice>('kokoro-female')
  const [music, setMusic] = useState<MusicChoice | null>(null)
  const launch = useLaunch()
  const script = text.trim()

  const submit = () => {
    if (image && script) void launch.launch(() => createVoiceover(image, script, voice, music))
  }

  return (
    <section className="upload">
      <label className="dropzone">
        <span className="dropzone__title">{image ? image.name : t('voiceover.chooseImage')}</span>
        <span className="dropzone__hint">{t('common.imageHint')}</span>
        <input
          className="visually-hidden"
          type="file"
          accept="image/jpeg,image/png,image/webp"
          aria-label={t('voiceover.imageInput')}
          disabled={launch.uploading}
          onChange={(event) => setImage(event.target.files?.[0] ?? null)}
        />
      </label>

      <label className="field">
        <span>{t('voiceover.text')}</span>
        <textarea
          className="voiceover__text"
          rows={6}
          value={text}
          placeholder={t('voiceover.textPlaceholder')}
          disabled={launch.uploading}
          onChange={(event) => setText(event.target.value)}
        />
      </label>

      <label className="field">
        <span>{t('common.voice')}</span>
        <select
          aria-label={t('common.voice')}
          value={voice}
          disabled={launch.uploading}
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

      <MusicPicker music={music} disabled={launch.uploading} onChange={setMusic} />

      <button
        type="button"
        className="button"
        disabled={!image || !script || launch.uploading}
        onClick={submit}
      >
        {t('common.makeVideo')}
      </button>

      <LaunchStatus launch={launch} />
    </section>
  )
}
