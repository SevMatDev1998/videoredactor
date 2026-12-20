import { useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router'
import {
  createDownload,
  createEdit,
  uploadSource,
  type CleanMode,
  type Frame,
  type Heading,
  type Rect,
  videoUrl,
  voiceSampleUrl,
  type TargetLanguage,
  type TextReader,
  type Voice,
} from '../api/client'
import {
  EMPTY_RANGE,
  exactClock,
  formatClock,
  parseTime,
  readRange,
  toRangeText,
  type RangeText,
} from '../format'
import { brandBottom } from '../brand'
import { fitVideoTop, startBox, type Size } from '../framing'
import { renderHeading } from '../heading'
import { holdAt } from '../player'
import { useBrand, type BrandEditor } from '../hooks/useBrand'
import { useDraft, type Draft } from '../hooks/useDraft'
import { useLaunch } from '../hooks/useLaunch'
import { useMusic } from '../hooks/useMusic'
import { useRenderJob } from '../hooks/useRenderJob'
import { useSpeech, type Speech } from '../hooks/useSpeech'
import { isHeard, snapEnd, snapStart } from '../sentences'
import { EDITOR } from '../pages'
import { VOICES } from '../voices'
import { BrandPicker } from './BrandPicker'
import { CleanModeSelect } from './CleanModeSelect'
import { ClipTranscript } from './ClipTranscript'
import { CropBox } from './CropBox'
import { FramePicker } from './FramePicker'
import { HeadingPicker } from './HeadingPicker'
import { TextReaderSelect } from './TextReaderSelect'
import { pickReader } from '../textReaders'
import { JobProgress } from './JobProgress'
import { MusicPicker } from './MusicPicker'
import { NewReel } from './NewReel'
import { RangePicker } from './RangePicker'
import { Step } from './Step'
import { LaunchStatus } from './LaunchStatus'
import { TranslationSelect } from './TranslationSelect'
import { useTranslation } from 'react-i18next'

interface Props {
  pollIntervalMs?: number
  readers?: TextReader[]
  onNew: () => void
}

interface FormProps extends Props {
  draft: Draft | null
  brand: BrandEditor
}

type TextSource = 'video' | 'own'

const speaksEnglish = (language: TargetLanguage | null) => language === null || language === 'en'
const SEEK_TOLERANCE = 0.3
const NO_HEADING: Heading = {
  text: '',
  place: 'top',
  size: 'medium',
  color: 'white',
  box: true,
  seconds: null,
}
const clockDown = (seconds: number) => formatClock(Math.floor(seconds * 10) / 10)
const clockUp = (seconds: number) => formatClock(Math.ceil(seconds * 10) / 10)

function snapRange(speech: Speech, value: RangeText, key: keyof RangeText): RangeText {
  const start = parseTime(value.start)
  const end = parseTime(value.end)
  if (key === 'start' && start !== null && isHeard(speech.heard, start, start)) {
    return { ...value, start: clockDown(snapStart(speech.words, start)) }
  }
  if (key === 'end' && end !== null && isHeard(speech.heard, end, end)) {
    return { ...value, end: clockUp(snapEnd(speech.words, end, start ?? 0)) }
  }
  return value
}

const snapBoth = (speech: Speech, value: RangeText) =>
  snapRange(speech, snapRange(speech, value, 'start'), 'end')

export function VideoEditor(props: Props) {
  const { draft, error } = useDraft()
  const brand = useBrand()
  return (
    <>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <EditorForm key={draft?.edit.id} draft={draft} brand={brand} {...props} />
    </>
  )
}

function EditorForm({ draft, brand, pollIntervalMs = 2000, readers = [], onNew }: FormProps) {
  const { t } = useTranslation()
  const saved = draft?.edit
  const [uploadingFile, setUploadingFile] = useState(false)
  const [editId, setEditId] = useState(saved?.id)
  const [url, setUrl] = useState('')
  const [rangeText, setRangeText] = useState<RangeText>(() =>
    saved
      ? {
          ...toRangeText(saved.clip_start, saved.clip_end),
          start: exactClock(saved.clip_start ?? 0),
        }
      : EMPTY_RANGE,
  )
  const [clean, setClean] = useState(saved?.clean ?? false)
  const [cleanMode, setCleanMode] = useState<CleanMode>(saved?.clean_mode ?? 'quality')
  const [reader, setReader] = useState<TextReader | null>(saved?.text_reader ?? null)
  const textReader = pickReader(readers, reader)
  const [translateTo, setTranslateTo] = useState<TargetLanguage | null>(saved?.translate_to ?? null)
  const [textSource, setTextSource] = useState<TextSource>(saved?.script ? 'own' : 'video')
  const [text, setText] = useState(saved?.script ?? '')
  const [dubbing, setDubbing] = useState(Boolean(saved?.voice && !saved.script))
  const [voice, setVoice] = useState<Voice>(saved?.voice ?? 'kokoro-female')
  const [brandShown, setBrandShown] = useState(saved?.branded ?? true)
  const [removeMusic, setRemoveMusic] = useState(saved?.remove_music ?? false)
  const [frame, setFrame] = useState<Frame>(saved?.frame ?? 'fit')
  const [zoom, setZoom] = useState(saved?.zoom ?? 1)
  const [crop, setCrop] = useState<Rect | null>(saved?.crop ?? null)
  const [player, setPlayer] = useState<HTMLVideoElement | null>(null)
  const [size, setSize] = useState<Size | null>(null)
  const [duration, setDuration] = useState<number | null>(null)
  const [snap, setSnap] = useState(true)
  const [heading, setHeading] = useState<Heading>(saved?.heading ?? NO_HEADING)
  const music = useMusic(draft?.music)
  const download = useRenderJob(pollIntervalMs)
  const launch = useLaunch()
  const source = download.job?.status === 'done' ? download.job : (draft?.source ?? null)
  const link = url.trim()
  const ownText = textSource === 'own'
  const script = text.trim()
  const speaks = ownText || dubbing
  const withoutMusic = removeMusic && !speaks
  const branded = brand.filled && brandShown
  const busy = download.busy || launch.uploading
  const { range } = readRange(rangeText)
  const start = range?.start
  const end = range?.end
  const manual = frame === 'manual'
  const headingText = heading.text.trim()
  const logoImage = brand.logo?.image ?? null
  const brandLayer = useMemo(
    () => (branded ? { look: brand.look, logo: logoImage } : null),
    [branded, brand.look, logoImage],
  )
  const headingRoom = useMemo(
    () => ({
      avoidBottom: brandLayer ? brandBottom(brandLayer.look, brandLayer.logo) : null,
      videoTop: frame === 'fit' && size ? fitVideoTop(size, zoom) : null,
    }),
    [brandLayer, frame, size, zoom],
  )
  const speech = useSpeech(source?.id ?? null, duration, range, pollIntervalMs)
  const lastHeard = useRef(speech.heard)

  useEffect(() => {
    const before = lastHeard.current
    lastHeard.current = speech.heard
    if (!snap || before === speech.heard) return
    setRangeText((current) => {
      const { range: chosen } = readRange(current)
      if (chosen?.start === undefined || chosen.end === undefined) return current
      const arrived =
        isHeard(speech.heard, chosen.start, chosen.end) &&
        !isHeard(before, chosen.start, chosen.end)
      return arrived ? snapBoth(speech, current) : current
    })
  }, [speech, snap])

  const adjustRange = (value: RangeText, key: keyof RangeText) =>
    snap ? snapRange(speech, value, key) : value

  const changeSnap = (next: boolean) => {
    setSnap(next)
    if (next) setRangeText((current) => snapBoth(speech, current))
  }

  const pickWord = (key: keyof RangeText, seconds: number) =>
    setRangeText((current) => ({
      ...current,
      [key]: key === 'start' ? clockDown(seconds) : clockUp(seconds),
    }))
  const box = manual ? (crop ?? (size ? startBox(size) : null)) : null

  useEffect(() => {
    if (!player) return
    const at = start ?? (manual ? 0 : undefined)
    if (at !== undefined && Math.abs(player.currentTime - at) > SEEK_TOLERANCE) holdAt(player, at)
  }, [manual, player, start])

  const watchVideo = (video: HTMLVideoElement) => {
    setPlayer(video)
    if (Number.isFinite(video.duration)) setDuration(video.duration)
    if (video.videoWidth && video.videoHeight) {
      setSize({ width: video.videoWidth, height: video.videoHeight })
    }
  }

  const loadFile = (file: File | undefined) => {
    if (!file) return
    setUploadingFile(true)
    setRangeText(EMPTY_RANGE)
    void download.start(() => uploadSource(file)).finally(() => setUploadingFile(false))
  }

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
      translate_to: ownText ? null : translateTo,
      voice: ownText || dubbing ? voice : null,
      text: ownText ? script : '',
      remove_music: withoutMusic,
      frame,
      zoom: manual ? 1 : zoom,
      crop: box,
      heading: headingText ? { ...heading, text: headingText } : null,
    }
    void launch.launch(async () => {
      await brand.save()
      const layer = branded ? await brand.render() : null
      const headingLayer = options.heading
        ? await renderHeading(options.heading, headingRoom)
        : null
      const job = await createEdit(
        source,
        start,
        end,
        options,
        music.choice,
        layer,
        headingLayer,
      )
      setEditId(job.id)
      return job
    })
  }

  const cleaning = t(clean ? `cleanup.${cleanMode}` : 'editor.noCleaning')
  const frameValue = [
    t(`frame.${frame}`),
    !manual && zoom !== 1 ? `${Math.round(zoom * 100)}%` : null,
  ]
    .filter(Boolean)
    .join(', ')
  const textValue = ownText
    ? t('editor.ownText')
    : translateTo
      ? t(`languages.${translateTo}`)
      : t('common.asInVideo')
  const musicValue = [
    withoutMusic ? t('editor.musicRemoved') : null,
    music.track?.file.name,
  ].filter(Boolean)

  if (!source) {
    return (
      <section className="upload">
        <h3 className="editor__question">{t('editor.question')}</h3>
        <div className="editor__start">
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
          <label
            className={`button button--ghost editor__file${busy ? ' editor__file--busy' : ''}`}
          >
            {t('editor.chooseFile')}
            <input
              className="visually-hidden"
              type="file"
              accept="video/*,.mkv"
              disabled={busy}
              onChange={(event) => {
                loadFile(event.target.files?.[0])
                event.target.value = ''
              }}
            />
          </label>
        </div>
        {download.uploading && (
          <p className="status">
            {t(uploadingFile ? 'common.uploadingVideo' : 'common.sendingLink')}
          </p>
        )}
        {download.job && !download.finished && <JobProgress job={download.job} />}
        {download.error && (
          <p className="error" role="alert">
            {download.error}
          </p>
        )}
      </section>
    )
  }

  return (
    <section className={`editor${manual ? ' editor--wide' : ''}`}>
      <div className="editor__header">
        <p className="youtube__title">{source.title}</p>
        <div className="editor__reel">
          {editId && (
            <Link className="button button--ghost" to={`${EDITOR.path}/${editId}`}>
              {t('editor.lastResult')}
            </Link>
          )}
          <NewReel onNew={onNew} />
        </div>
      </div>

      <div className="editor__player">
        <RangePicker
          src={videoUrl(source.id)}
          value={rangeText}
          disabled={busy}
          onChange={setRangeText}
          onVideo={watchVideo}
          framing={manual}
          adjust={adjustRange}
        >
          {box && player && size && (
            <CropBox video={player} size={size} box={box} disabled={busy} onChange={setCrop} />
          )}
        </RangePicker>
        <ClipTranscript
          speech={speech}
          duration={duration}
          start={start}
          end={end}
          snap={snap}
          disabled={busy}
          onSnapChange={changeSnap}
          onPick={pickWord}
          onSeek={(seconds) => player && holdAt(player, seconds)}
        />
      </div>

      <div className="editor__settings">
        <div className="steps">
          <Step icon="text" title={t('editor.textStep')} value={textValue} open>
            <label className="field">
              <span>{t('editor.textSource')}</span>
              <select
                aria-label={t('editor.textSource')}
                value={textSource}
                disabled={busy}
                onChange={(event) => setTextSource(event.target.value as TextSource)}
              >
                <option value="video">{t('editor.textFromVideo')}</option>
                <option value="own">{t('editor.ownText')}</option>
              </select>
            </label>
            {ownText ? (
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
                <p className="status">{t('editor.ownTextHint')}</p>
              </>
            ) : (
              <TranslationSelect
                label={t('common.subtitles')}
                noneLabel={t('common.asInVideo')}
                value={translateTo}
                disabled={busy}
                onChange={chooseSubtitles}
              />
            )}
          </Step>

          <Step icon="camera" title={t('frame.step')} value={frameValue}>
            <FramePicker
              frame={frame}
              zoom={zoom}
              crop={box}
              size={size}
              bestHeight={source.best_height ?? null}
              disabled={busy}
              onFrameChange={setFrame}
              onZoomChange={setZoom}
            />
          </Step>

          <Step icon="text" title={t('heading.step')} value={headingText || t('heading.none')}>
            <HeadingPicker
              look={heading}
              room={headingRoom}
              brand={brandLayer}
              fit={frame === 'fit'}
              videoSrc={`${videoUrl(source.id)}#t=${start || 0.1}`}
              disabled={busy}
              onChange={(change) => setHeading((now) => ({ ...now, ...change }))}
            />
          </Step>

          <Step
            icon="voice"
            title={t('editor.voiceStep')}
            value={speaks ? t(`voices.${voice}`) : t('editor.originalSound')}
          >
            {!ownText && (
              <label className="checkbox">
                <input
                  type="checkbox"
                  checked={dubbing}
                  disabled={busy || !speaksEnglish(translateTo)}
                  onChange={(event) => setDubbing(event.target.checked)}
                />
                {t('editor.dub')}
              </label>
            )}
            {!ownText && !speaksEnglish(translateTo) && (
              <p className="status">{t('editor.englishOnly')}</p>
            )}
            {speaks && (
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
          </Step>

          <Step
            icon="music"
            title={t('editor.musicStep')}
            value={musicValue.join(', ') || t('editor.noMusic')}
          >
            {speaks ? (
              <p className="status">{t('editor.musicGone')}</p>
            ) : (
              <label className="checkbox">
                <input
                  type="checkbox"
                  checked={removeMusic}
                  disabled={busy}
                  onChange={(event) => setRemoveMusic(event.target.checked)}
                />
                {t('editor.removeMusic')}
              </label>
            )}
            <MusicPicker music={music} disabled={busy} pollIntervalMs={pollIntervalMs} />
          </Step>

          <Step
            icon="brand"
            title={t('brand.step')}
            value={branded ? brand.look.name.trim() || t('brand.logoOnly') : t('brand.none')}
          >
            <BrandPicker
              brand={brand}
              shown={brandShown}
              videoSrc={`${videoUrl(source.id)}#t=${start || 0.1}`}
              disabled={busy}
              onShownChange={setBrandShown}
            />
          </Step>

          <Step icon="clean" title={t('editor.cleanStep')} value={cleaning}>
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
          </Step>
        </div>

        <div className="editor__submit">
          <LaunchStatus launch={launch} />
          <button
            type="button"
            className="button"
            disabled={
              start === undefined ||
              end === undefined ||
              (ownText && !script) ||
              (manual && !box) ||
              !music.ready ||
              brand.loading ||
              busy
            }
            onClick={submit}
          >
            {t('common.makeVideo')}
          </button>
        </div>
      </div>
    </section>
  )
}
