import { useEffect, useState, type ReactNode } from 'react'
import { Navigate, NavLink, useLocation, useNavigate } from 'react-router'
import {
  createJob,
  getTextReaders,
  LOGGED_OUT_EVENT,
  logOut as endSession,
  type Job,
  type JobOptions,
  type TextReader,
} from './api/client'
import { ClipMaker } from './components/ClipMaker'
import { VoiceoverMaker } from './components/VoiceoverMaker'
import { JobResult } from './components/JobResult'
import { LoginPage } from './components/LoginPage'
import { UiLanguageSwitch } from './components/UiLanguageSwitch'
import { LaunchStatus } from './components/LaunchStatus'
import { PageIntro } from './components/PageIntro'
import { ReelMaker } from './components/ReelMaker'
import { UploadForm } from './components/UploadForm'
import { VideoCleaner } from './components/VideoCleaner'
import { VideoEditor } from './components/VideoEditor'
import { VideoToAudio } from './components/VideoToAudio'
import { YoutubeDownloader } from './components/YoutubeDownloader'
import { useLaunch } from './hooks/useLaunch'
import { PAGES, type PageId } from './pages'
import './App.css'
import { useTranslation } from 'react-i18next'

interface Props {
  pollIntervalMs?: number
}

const LOGIN_KEY = 'vt-logged-in'

export default function App({ pollIntervalMs = 2000 }: Props) {
  const { t } = useTranslation()
  const [file, setFile] = useState<File | null>(null)
  const [options, setOptions] = useState<JobOptions>({
    language: 'auto',
    diarize: true,
    translate_to: null,
  })
  const [formKey, setFormKey] = useState(0)
  const [downloaded, setDownloaded] = useState<Job | null>(null)
  const [loggedIn, setLoggedIn] = useState(() => localStorage.getItem(LOGIN_KEY) === '1')
  const [readers, setReaders] = useState<TextReader[]>([])
  const location = useLocation()
  const navigate = useNavigate()
  const [, section, jobId] = location.pathname.split('/')
  const page = PAGES.find((candidate) => candidate.path === `/${section}`)
  const transcribe = useLaunch()

  const submit = () => {
    if (file) void transcribe.launch(() => createJob(file, options))
  }

  const sendToRecognition = (audio: File) => {
    setFormKey((key) => key + 1)
    setFile(audio)
    void navigate('/transcribe')
  }

  const makeClip = (source: Job) => {
    setDownloaded(source)
    void navigate('/clip')
  }

  useEffect(() => {
    if (!loggedIn) return
    getTextReaders()
      .then(setReaders)
      .catch(() => setReaders([]))
  }, [loggedIn])

  useEffect(() => {
    if (page) document.title = `${t(`pages.${page.id}.title`)} | Videotranslator`
  }, [page, t])

  const logIn = () => {
    localStorage.setItem(LOGIN_KEY, '1')
    setLoggedIn(true)
  }

  const forget = () => {
    localStorage.removeItem(LOGIN_KEY)
    setLoggedIn(false)
  }

  const logOut = () => {
    void endSession()
      .catch(() => undefined)
      .finally(forget)
  }

  useEffect(() => {
    window.addEventListener(LOGGED_OUT_EVENT, forget)
    return () => window.removeEventListener(LOGGED_OUT_EVENT, forget)
  }, [])

  if (!loggedIn) {
    return (
      <main className="app">
        <header className="app__header">
          <h1>Videotranslator</h1>
          <UiLanguageSwitch />
        </header>
        <LoginPage onLogin={logIn} />
      </main>
    )
  }

  if (!page) return <Navigate to="/transcribe" replace />

  const content: Record<PageId, ReactNode> = {
    transcribe: (
      <>
        <UploadForm
          key={formKey}
          file={file}
          options={options}
          busy={transcribe.uploading}
          onFileChange={setFile}
          onOptionsChange={setOptions}
          onSubmit={submit}
          pollIntervalMs={pollIntervalMs}
        />
        <LaunchStatus launch={transcribe} />
      </>
    ),
    audio: <VideoToAudio onUseAudio={sendToRecognition} pollIntervalMs={pollIntervalMs} />,
    reel: <ReelMaker pollIntervalMs={pollIntervalMs} />,
    clip: (
      <ClipMaker key={downloaded?.id} pollIntervalMs={pollIntervalMs} downloaded={downloaded} />
    ),
    voiceover: <VoiceoverMaker />,
    youtube: <YoutubeDownloader pollIntervalMs={pollIntervalMs} onMakeClip={makeClip} />,
    cleanup: <VideoCleaner pollIntervalMs={pollIntervalMs} readers={readers} />,
    editor: <VideoEditor pollIntervalMs={pollIntervalMs} readers={readers} />,
  }

  return (
    <main className="app">
      <header className="app__header">
        <h1>Videotranslator</h1>
        <div className="app__actions">
          <UiLanguageSwitch />
          <button type="button" className="button button--ghost" onClick={logOut}>
            {t('app.logout')}
          </button>
        </div>
      </header>
      <nav className="tabs" aria-label={t('app.sections')}>
        {PAGES.map(({ id, path }) => (
          <NavLink
            key={id}
            to={path}
            className={({ isActive }) => `tabs__tab${isActive ? ' tabs__tab--active' : ''}`}
          >
            {t(`pages.${id}.label`)}
          </NavLink>
        ))}
      </nav>
      {PAGES.map((candidate) => (
        <div key={candidate.id} className="panel" hidden={page.id !== candidate.id}>
          <PageIntro page={candidate} />
          {jobId && page.id === candidate.id && (
            <JobResult
              key={jobId}
              jobId={jobId}
              pollIntervalMs={pollIntervalMs}
              onBack={() => void navigate(candidate.path)}
            />
          )}
          <div className="panel__body" hidden={Boolean(jobId)}>
            {content[candidate.id]}
          </div>
        </div>
      ))}
    </main>
  )
}
