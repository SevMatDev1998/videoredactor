import { useState } from 'react'
import {
  createDownload,
  createEdit,
  type CleanMode,
  videoUrl,
  voiceSampleUrl,
  type MusicChoice,
  type TargetLanguage,
  type TextReader,
  type Voice,
} from '../api/client'
import { EMPTY_RANGE, readRange, type RangeText } from '../format'
import { useLaunch } from '../hooks/useLaunch'
import { useRenderJob } from '../hooks/useRenderJob'
import { VOICES } from '../voices'
import { CleanModeSelect } from './CleanModeSelect'
import { TextReaderSelect } from './TextReaderSelect'
import { pickReader } from '../textReaders'
import { JobProgress } from './JobProgress'
import { MusicPicker } from './MusicPicker'
import { RangePicker } from './RangePicker'
import { LaunchStatus } from './LaunchStatus'
import { TranslationSelect } from './TranslationSelect'
import { useTranslation } from 'react-i18next'

interface Props {
  pollIntervalMs?: number
  readers?: TextReader[]
}

const speaksEnglish = (language: TargetLanguage | null) => language === null || language === 'en'

export function VideoEditor({ pollIntervalMs = 2000, readers = [] }: Props) {
  const { t } = useTranslation()
  const [url, setUrl] = useState('')
  const [rangeText, setRangeText] = useState<RangeText>(EMPTY_RANGE)
  const [clean, setClean] = useState(false)
  const [cleanMode, setCleanMode] = useState<CleanMode>('quality')
  const [reader, setReader] = useState<TextReader | null>(null)
  const textReader = pickReader(readers, reader)
  const [translateTo, setTranslateTo] = useState<TargetLanguage | null>(null)
  const [dubbing, setDubbing] = useState(false)
  const [voice, setVoice] = useState<Voice>('kokoro-female')
  const [music, setMusic] = useState<MusicChoice | null>(null)
  const download = useRenderJob(pollIntervalMs)
  const launch = useLaunch()
  const source = download.job?.status === 'done' ? download.job : null
  const link = url.trim()
  const busy = download.busy || launch.uploading
  const { range } = readRange(rangeText)
  const start = range?.start
  const end = range?.end

  const load = () => {
    if (!link) return
    setRangeText(EMPTY_RANGE)
    void download.start(() => createDownload(link, 'video'))
  }

  const chooseSubtitles = (language: TargetLanguage | null) => {
    setTranslateTo(language)
    if (!speaksEnglish(language)) setDubbing(false)
  }

  const submit = () => {
    if (!source || start === undefined || end === undefined) return
    const options = {
      clean,
      clean_mode: cleanMode,
      text_reader: textReader,
      translate_to: translateTo,
      voice: dubbing ? voice : null,
    }
    void launch.launch(() => createEdit(source, start, end, options, music))
  }

  return (
    <section className="upload">
      <label className="field">
        <span>{t('common.linkLabel')}</span>
        <input
          className="youtube__url"
          type="url"
          aria-label={t('common.videoLink')}
          placeholder={t('common.linkPlaceholder')}
          value={url}
          disabled={busy}
          onChange={(event) => setUrl(event.target.value)}
        />
      </label>
      <button type="button" className="button" disabled={!link || busy} onClick={load}>
        {t('editor.load')}
      </button>

      {download.uploading && <p className="status">{t('common.sendingLink')}</p>}
      {download.job && !download.finished && <JobProgress job={download.job} />}
      {download.error && (
        <p className="error" role="alert">
          {download.error}
        </p>
      )}

      {source && (
        <>
          <p className="youtube__title">{source.title}</p>
          <RangePicker
            src={videoUrl(source.id)}
            value={rangeText}
            disabled={busy}
            onChange={setRangeText}
          />

          <label className="checkbox">
            <input
              type="checkbox"
              checked={clean}
              disabled={busy}
              onChange={(event) => setClean(event.target.checked)}
            />
            {t('editor.clean')}
          </label>
          {clean && (
            <>
              <CleanModeSelect value={cleanMode} disabled={busy} onChange={setCleanMode} />
              <TextReaderSelect
                readers={readers}
                value={textReader}
                disabled={busy}
                onChange={setReader}
              />
            </>
          )}

          <TranslationSelect
            label={t('common.subtitles')}
            noneLabel={t('common.asInVideo')}
            value={translateTo}
            disabled={busy}
            onChange={chooseSubtitles}
          />

          <label className="checkbox">
            <input
              type="checkbox"
              checked={dubbing}
              disabled={busy || !speaksEnglish(translateTo)}
              onChange={(event) => setDubbing(event.target.checked)}
            />
            {t('editor.dub')}
          </label>
          {!speaksEnglish(translateTo) && <p className="status">{t('editor.englishOnly')}</p>}

          {dubbing && (
            <>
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

          <MusicPicker music={music} disabled={busy} onChange={setMusic} />

          <button
            type="button"
            className="button"
            disabled={start === undefined || end === undefined || busy}
            onClick={submit}
          >
            {t('common.makeVideo')}
          </button>
        </>
      )}

      <LaunchStatus launch={launch} />
    </section>
  )
}
