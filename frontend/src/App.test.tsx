import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, test, vi } from 'vitest'
import { MemoryRouter } from 'react-router'
import App from './App'
import { extractAudio } from './audio/extractAudio'
import { jsonResponse, loadFromYoutube, makeJob, stubFetch, youtubeResponses } from './test/fakes'

vi.mock('./audio/extractAudio', () => ({ extractAudio: vi.fn() }))

function renderApp(path = '/transcribe', loggedIn = true) {
  if (loggedIn) localStorage.setItem('vt-logged-in', '1')
  else localStorage.removeItem('vt-logged-in')
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App pollIntervalMs={5} />
    </MemoryRouter>,
  )
}

const video = () => new File(['data'], 'IMG_1769.MOV', { type: 'video/quicktime' })

test('uploads a video and shows the transcript with download links', async () => {
  const user = userEvent.setup()
  const fetchMock = stubFetch(
    jsonResponse(makeJob({ language: 'hy' }), 202),
    jsonResponse(
      makeJob({
        status: 'done',
        progress: 1,
        language: 'hy',
        detected_language: 'hy',
        segments: [{ start: 61, end: 63, text: 'Բարեւ' }],
      }),
    ),
  )
  renderApp()

  await user.upload(screen.getByLabelText('Видеофайл'), video())
  await user.selectOptions(screen.getByRole('combobox', { name: 'Язык' }), 'hy')
  await user.click(screen.getByRole('button', { name: 'Распознать' }))

  expect(await screen.findByText('Բարեւ')).toBeInTheDocument()
  expect(screen.getByText('00:01:01')).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Скачать .srt' })).toHaveAttribute(
    'href',
    '/api/jobs/job1/srt',
  )
  expect(screen.getByRole('link', { name: 'Скачать .txt' })).toHaveAttribute(
    'href',
    '/api/jobs/job1/txt',
  )

  const [url, init] = fetchMock.mock.calls[0] ?? []
  expect(url).toBe('/api/jobs')
  const body = init?.body as FormData
  expect(body.get('language')).toBe('hy')
  expect(body.get('diarize')).toBe('true')
  expect((body.get('file') as File).name).toBe('IMG_1769.MOV')
})

test('disables the submit button until a file is chosen', () => {
  renderApp()
  expect(screen.getByRole('button', { name: 'Распознать' })).toBeDisabled()
})

test('shows the backend error when the upload is rejected', async () => {
  const user = userEvent.setup()
  stubFetch(jsonResponse({ detail: 'Неподдерживаемый формат файла. Подходят: mp4' }, 415))
  renderApp()

  await user.upload(screen.getByLabelText('Видеофайл'), video())
  await user.click(screen.getByRole('button', { name: 'Распознать' }))

  expect(
    await screen.findByText('Неподдерживаемый формат файла. Подходят: mp4'),
  ).toBeInTheDocument()
})

test('shows the job error when processing failed', async () => {
  const user = userEvent.setup()
  stubFetch(
    jsonResponse(makeJob(), 202),
    jsonResponse(makeJob({ status: 'failed', error: 'Не удалось извлечь звук из файла' })),
  )
  renderApp()

  await user.upload(screen.getByLabelText('Видеофайл'), video())
  await user.click(screen.getByRole('button', { name: 'Распознать' }))

  expect(await screen.findByText('Не удалось извлечь звук из файла')).toBeInTheDocument()
})

test('starts over with a new file after a result', async () => {
  const user = userEvent.setup()
  stubFetch(jsonResponse(makeJob(), 202), jsonResponse(makeJob({ status: 'done', progress: 1 })))
  renderApp()

  await user.upload(screen.getByLabelText('Видеофайл'), video())
  await user.click(screen.getByRole('button', { name: 'Распознать' }))
  await user.click(await screen.findByRole('button', { name: 'Сделать еще' }))

  expect(screen.getByRole('button', { name: 'Распознать' })).toBeVisible()
  expect(screen.queryByRole('link', { name: 'Скачать .srt' })).not.toBeInTheDocument()
})

test('opens the result page after the start and finds it again after a reload', async () => {
  const user = userEvent.setup()
  stubFetch(jsonResponse(makeJob({ id: 'abc' }), 202), jsonResponse(makeJob({ id: 'abc' })))
  const first = renderApp()

  await user.upload(screen.getByLabelText('Видеофайл'), video())
  await user.click(screen.getByRole('button', { name: 'Распознать' }))
  expect(await screen.findByText('В очереди')).toBeVisible()
  expect(screen.queryByRole('button', { name: 'Распознать' })).not.toBeInTheDocument()
  first.unmount()

  stubFetch(jsonResponse(makeJob({ id: 'abc', kind: 'edit', status: 'done', progress: 1 })))
  renderApp('/editor/abc')
  expect(screen.getByRole('heading', { level: 2, name: 'Видеоредактор' })).toBeVisible()
  expect(await screen.findByRole('link', { name: 'Скачать ролик' })).toHaveAttribute(
    'href',
    '/api/jobs/abc/video',
  )
})

test('says when the result from the address is gone', async () => {
  stubFetch(jsonResponse({ detail: 'Задача не найдена' }, 404))
  renderApp('/editor/gone')

  expect(await screen.findByText('Результат не найден. Возможно, он уже удален.')).toBeVisible()
})

test('labels speakers and lets the user turn diarization off', async () => {
  const user = userEvent.setup()
  const fetchMock = stubFetch(
    jsonResponse(makeJob(), 202),
    jsonResponse(
      makeJob({
        status: 'done',
        progress: 1,
        segments: [
          { start: 0, end: 1, text: 'Привет', speaker: 1 },
          { start: 1, end: 2, text: 'Здравствуй', speaker: 2 },
        ],
      }),
    ),
  )
  renderApp()

  const checkbox = screen.getByLabelText('Разделять по говорящим')
  expect(checkbox).toBeChecked()
  await user.click(checkbox)
  await user.upload(screen.getByLabelText('Видеофайл'), video())
  await user.click(screen.getByRole('button', { name: 'Распознать' }))

  expect(await screen.findByText('Спикер 1')).toBeInTheDocument()
  expect(screen.getByText('Спикер 2')).toBeInTheDocument()
  const body = fetchMock.mock.calls[0]?.[1]?.body as FormData
  expect(body.get('diarize')).toBe('false')
})

test('sends extracted audio to the recognition page', async () => {
  const user = userEvent.setup()
  const audio = new File(['sound'], 'IMG_1769.m4a', { type: 'audio/mp4' })
  vi.mocked(extractAudio).mockResolvedValue(audio)
  URL.createObjectURL = vi.fn(() => 'blob:audio')
  URL.revokeObjectURL = vi.fn()
  renderApp()

  await user.click(screen.getByRole('link', { name: 'Видео в аудио' }))
  await user.upload(screen.getByLabelText('Видео для извлечения звука'), video())
  await user.click(screen.getByRole('button', { name: 'Извлечь звук' }))
  await user.click(await screen.findByRole('button', { name: 'Распознать этот файл' }))

  expect(screen.getByRole('link', { name: 'Распознавание' })).toHaveAttribute(
    'aria-current',
    'page',
  )
  expect(screen.getByText('IMG_1769.m4a')).toBeVisible()
  expect(screen.getByRole('button', { name: 'Распознать' })).toBeEnabled()
})

test('translates into the chosen language and shows the original under it', async () => {
  const user = userEvent.setup()
  const fetchMock = stubFetch(
    jsonResponse(makeJob({ translate_to: 'ru' }), 202),
    jsonResponse(
      makeJob({
        status: 'done',
        progress: 1,
        translate_to: 'ru',
        segments: [{ start: 0, end: 1, text: 'Բարեւ', translation: 'Привет' }],
      }),
    ),
  )
  renderApp()

  await user.selectOptions(screen.getByLabelText('Перевод'), 'ru')
  await user.upload(screen.getByLabelText('Видеофайл'), video())
  await user.click(screen.getByRole('button', { name: 'Распознать' }))

  expect(await screen.findByText('Привет')).toBeInTheDocument()
  expect(screen.getByText('Բարեւ')).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Скачать .srt' })).toHaveAttribute(
    'href',
    '/api/jobs/job1/srt',
  )
  expect(screen.getByRole('link', { name: 'Оригинал .srt' })).toHaveAttribute(
    'href',
    '/api/jobs/job1/srt?original=true',
  )
  const body = fetchMock.mock.calls[0]?.[1]?.body as FormData
  expect(body.get('translate_to')).toBe('ru')
})

test('does not send a translation language by default', async () => {
  const user = userEvent.setup()
  const fetchMock = stubFetch(jsonResponse(makeJob(), 202), jsonResponse(makeJob()))
  renderApp()

  expect(screen.getByLabelText('Перевод')).toHaveValue('')
  await user.upload(screen.getByLabelText('Видеофайл'), video())
  await user.click(screen.getByRole('button', { name: 'Распознать' }))

  const body = fetchMock.mock.calls[0]?.[1]?.body as FormData
  expect(body.has('translate_to')).toBe(false)
})

test('shows a translation warning next to a finished transcript', async () => {
  const user = userEvent.setup()
  stubFetch(
    jsonResponse(makeJob(), 202),
    jsonResponse(
      makeJob({
        status: 'done',
        progress: 1,
        error: 'Перевод не выполнен: Переводчик недоступен',
        segments: [{ start: 0, end: 1, text: 'Привет' }],
      }),
    ),
  )
  renderApp()

  await user.upload(screen.getByLabelText('Видеофайл'), video())
  await user.click(screen.getByRole('button', { name: 'Распознать' }))

  expect(await screen.findByText('Привет')).toBeInTheDocument()
  expect(screen.getByRole('alert')).toHaveTextContent('Перевод не выполнен')
})

test('opens the reel page from the menu', async () => {
  const user = userEvent.setup()
  renderApp()

  expect(screen.getByLabelText('Видео для ролика')).not.toBeVisible()
  await user.click(screen.getByRole('link', { name: 'Ролик' }))
  expect(screen.getByLabelText('Видео для ролика')).toBeVisible()
  expect(screen.getByRole('link', { name: 'Ролик' })).toHaveAttribute('aria-current', 'page')
})

test('opens the clip page from the menu', async () => {
  const user = userEvent.setup()
  renderApp()

  expect(screen.getByLabelText('Видео для отрывка')).not.toBeVisible()
  await user.click(screen.getByRole('link', { name: 'Отрывок' }))
  expect(screen.getByLabelText('Видео для отрывка')).toBeVisible()
})

test('opens the voiceover page from the menu', async () => {
  const user = userEvent.setup()
  renderApp()

  expect(screen.getByLabelText('Картинка для озвучки')).not.toBeVisible()
  await user.click(screen.getByRole('link', { name: 'Озвучка' }))
  expect(screen.getByLabelText('Картинка для озвучки')).toBeVisible()
})

test('opens a downloaded YouTube video on the clip page', async () => {
  const user = userEvent.setup()
  const done = makeJob({
    id: 'yt1',
    kind: 'download',
    download_mode: 'video',
    status: 'done',
    progress: 1,
    title: 'Me at the zoo',
  })
  stubFetch(jsonResponse({ ...done, status: 'queued' }, 202), jsonResponse(done))
  renderApp('/youtube')
  const heading = screen.getByRole('heading', { level: 2, name: 'Скачать видео' })
  const page = within(heading.closest('.panel') as HTMLElement)

  await user.type(page.getByLabelText('Ссылка на видео'), 'https://youtu.be/jNQXAC9IVRw')
  await user.click(page.getByRole('button', { name: 'Скачать' }))
  await user.click(await page.findByRole('button', { name: 'Сделать отрывок' }))

  expect(screen.getByRole('heading', { level: 2, name: 'Отрывок с субтитрами' })).toBeVisible()
  expect(screen.getByLabelText('Исходное видео')).toHaveAttribute('src', '/api/jobs/yt1/video')
})

test('redirects the root address to the editor', () => {
  renderApp('/')
  expect(screen.getByRole('heading', { level: 2, name: 'Видеоредактор' })).toBeVisible()
  expect(screen.getByRole('link', { name: 'Создать' })).toHaveAttribute('aria-current')
  expect(screen.queryByRole('navigation', { name: 'Инструменты' })).not.toBeInTheDocument()
})

test('moves between the sections and their tools', async () => {
  const user = userEvent.setup()
  stubFetch(jsonResponse(null))
  renderApp('/editor')
  await user.click(screen.getByRole('link', { name: 'Инструменты' }))
  expect(screen.getByRole('link', { name: 'Инструменты' })).toHaveAttribute('aria-current')

  const tools = within(screen.getByRole('navigation', { name: 'Инструменты' }))
  await user.click(tools.getByRole('link', { name: 'Чистка' }))
  expect(screen.getByRole('heading', { level: 2, name: 'Чистка видео' })).toBeVisible()
  expect(screen.getByRole('link', { name: 'Инструменты' })).toHaveAttribute('aria-current')

  await user.click(screen.getByRole('link', { name: 'Instagram' }))
  expect(await screen.findByText(/Instagram не подключен/)).toBeVisible()
})

test.each([
  ['/transcribe', 'Распознавание речи', 'Превращает речь из видео или аудио в текст'],
  ['/audio', 'Видео в аудио', 'Вытаскивает звук из видео'],
  ['/reel', 'Ролик с фото', 'на экране фото человека'],
  ['/clip', 'Отрывок с субтитрами', 'Вырезает кусок из длинного видео'],
  ['/voiceover', 'Озвучка цитаты', 'Голос читает твой английский текст'],
  ['/youtube', 'Скачать видео', 'Скачивает видео или звук с YouTube или Instagram'],
  ['/cleanup', 'Чистка видео', 'Сам находит в видео надписи и лого'],
  ['/split', 'Отделить речь от музыки', 'Делит звук на две дорожки'],
  ['/instagram', 'Instagram', 'Показывает подключенный аккаунт'],
  ['/editor', 'Видеоредактор', 'Делает готовый ролик для Reels из видео с YouTube или Instagram'],
])('page %s explains what it does and how to use it', async (path, title, summary) => {
  const user = userEvent.setup()
  stubFetch(jsonResponse(null))
  renderApp(path)
  const heading = screen.getByRole('heading', { level: 2, name: title })
  expect(heading).toBeVisible()
  const intro = heading.closest('header') as HTMLElement
  await user.click(within(intro).getByText('Как пользоваться'))
  expect(within(intro).getByText(new RegExp(summary))).toBeVisible()
  expect(within(intro).getAllByRole('listitem').length).toBeGreaterThanOrEqual(3)
  expect(document.title).toBe(`${title} | Videotranslator`)
})

test('recognizes the sound of a YouTube video', async () => {
  const user = userEvent.setup()
  const fetchMock = stubFetch(...youtubeResponses('Zoo', 'audio'))
  renderApp()
  const heading = screen.getByRole('heading', { level: 2, name: 'Распознавание речи' })
  const page = within(heading.closest('.panel') as HTMLElement)

  await loadFromYoutube(user, page)
  expect(await page.findByText('Zoo.m4a')).toBeInTheDocument()

  const body = fetchMock.mock.calls[0]?.[1]?.body as FormData
  expect(body.get('mode')).toBe('audio')
})

test('asks to log in before showing any page', async () => {
  const user = userEvent.setup()
  stubFetch(new Response(null, { status: 204 }))
  renderApp('/editor', false)

  expect(screen.getByRole('heading', { name: 'Вход' })).toBeVisible()
  expect(screen.queryByRole('navigation', { name: 'Разделы' })).not.toBeInTheDocument()
  await user.type(screen.getByLabelText('Логин'), 'admin')
  await user.type(screen.getByLabelText('Пароль'), 's3cret')
  await user.click(screen.getByRole('button', { name: 'Войти' }))

  expect(screen.getByRole('heading', { level: 2, name: 'Видеоредактор' })).toBeVisible()
  expect(localStorage.getItem('vt-logged-in')).toBe('1')
})

test('logs out back to the login page and tells the server', async () => {
  const user = userEvent.setup()
  const fetchMock = stubFetch(new Response(null, { status: 204 }))
  renderApp()

  await user.click(screen.getByRole('button', { name: 'Выйти' }))

  expect(await screen.findByRole('heading', { name: 'Вход' })).toBeVisible()
  expect(localStorage.getItem('vt-logged-in')).toBeNull()
  const [url, init] = fetchMock.mock.calls[0] ?? []
  expect(url).toBe('/api/logout')
  expect(init?.method).toBe('POST')
})

test('goes back to login when the server says the session is over', async () => {
  vi.stubGlobal('fetch', () => Promise.resolve(jsonResponse({ detail: 'Нужно войти' }, 401)))
  renderApp()

  expect(await screen.findByRole('heading', { name: 'Вход' })).toBeVisible()
  expect(localStorage.getItem('vt-logged-in')).toBeNull()
})

test('switches the whole interface to English and remembers it', async () => {
  const user = userEvent.setup()
  renderApp('/editor')

  await user.selectOptions(screen.getByLabelText('Язык интерфейса'), 'en')

  expect(screen.getByRole('heading', { level: 2, name: 'Video editor' })).toBeVisible()
  expect(screen.getByRole('link', { name: 'Tools' })).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Log out' })).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Load video' })).toBeInTheDocument()
  expect(localStorage.getItem('vt-language')).toBe('en')
  expect(document.documentElement.lang).toBe('en')
})

test('lets you pick the language before logging in', async () => {
  const user = userEvent.setup()
  renderApp('/editor', false)

  await user.selectOptions(screen.getByLabelText('Язык интерфейса'), 'en')

  expect(screen.getByRole('heading', { name: 'Sign in' })).toBeVisible()
  expect(screen.getByLabelText('Password')).toBeInTheDocument()
})

test.each([
  '/transcribe',
  '/audio',
  '/reel',
  '/clip',
  '/voiceover',
  '/youtube',
  '/cleanup',
  '/split',
  '/editor',
  '/instagram',
])('leaves no Russian on %s in English', async (path) => {
  const user = userEvent.setup()
  stubFetch(jsonResponse(null))
  renderApp(path)
  await user.selectOptions(screen.getByLabelText('Язык интерфейса'), 'en')

  const panel = screen.getByRole('heading', { level: 2 }).closest('.panel') as HTMLElement
  expect(panel.textContent).not.toMatch(/[А-Яа-я]/)
})
