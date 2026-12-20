import { fireEvent, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, test, vi } from 'vitest'
import { findOpenedJob, renderPage } from '../test/router'
import { TEXT_READERS, jsonResponse, makeJob, stubFetch } from '../test/fakes'
import type { Heading } from '../api/client'
import { VideoEditor } from './VideoEditor'

vi.mock('../brand', () => ({
  brandBottom: () => 420,
  loadBrandFont: async () => undefined,
  paintBrand: () => undefined,
  renderBrand: async () => new File(['layer'], 'brand.png', { type: 'image/png' }),
}))

const renderHeading = vi.fn(async () => new File(['title'], 'heading.png', { type: 'image/png' }))

vi.mock('../heading', () => ({
  bandOf: (look: { place: string; text: string }) =>
    look.place === 'bar' && look.text.trim() ? 288 : 0,
  loadHeadingFont: async () => undefined,
  paintHeading: () => undefined,
  renderHeading: (...args: unknown[]) => renderHeading(...(args as [])),
}))

const URL_TEXT = 'https://youtu.be/jNQXAC9IVRw'

const downloaded = makeJob({
  id: 'yt1',
  kind: 'download',
  download_mode: 'video',
  status: 'done',
  progress: 1,
  title: 'Me at the zoo',
})
const edit = (overrides: Parameters<typeof makeJob>[0] = {}) =>
  makeJob({ id: 'edit1', kind: 'edit', ...overrides })

function readForm(form: FormData) {
  const fields: Record<string, FormDataEntryValue> = {}
  form.forEach((value, name) => {
    fields[name] = value
  })
  return fields
}

async function loadVideo(user: ReturnType<typeof userEvent.setup>) {
  await user.type(screen.getByLabelText('Ссылка на видео'), URL_TEXT)
  await user.click(screen.getByRole('button', { name: 'Загрузить видео' }))
  return screen.findByLabelText('Исходное видео')
}

test('downloads, cleans, dubs and renders the chosen piece', async () => {
  const user = userEvent.setup()
  const downloadFetch = stubFetch(
    jsonResponse({ ...downloaded, status: 'queued' }, 202),
    jsonResponse(downloaded),
  )
  renderPage(<VideoEditor pollIntervalMs={5} readers={TEXT_READERS} onNew={vi.fn()} />, '/editor')

  const player = (await loadVideo(user)) as HTMLVideoElement
  expect(player).toHaveAttribute('src', '/api/jobs/yt1/video')
  expect(screen.getByText('Me at the zoo')).toBeInTheDocument()
  const downloadBody = downloadFetch.mock.calls[0]?.[1]?.body as FormData
  expect(downloadBody.get('mode')).toBe('video')

  Object.defineProperty(player, 'duration', { value: 19, configurable: true })
  await user.click(screen.getByRole('button', { name: 'Все видео' }))
  await user.click(screen.getByLabelText('Убрать надписи и лого'))
  expect(screen.getByLabelText('Способ чистки')).toHaveValue('quality')
  await user.selectOptions(screen.getByLabelText('Способ чистки'), 'fast')
  expect(screen.getByLabelText('Чем искать текст')).toHaveValue('vision')
  await user.selectOptions(screen.getByLabelText('Чем искать текст'), 'rapid')
  await user.selectOptions(screen.getByLabelText('Субтитры'), 'en')
  await user.click(screen.getByLabelText('Заменить голос'))
  await user.selectOptions(screen.getByLabelText('Голос'), 'chatterbox-male')

  const editFetch = stubFetch(
    jsonResponse(edit(), 202),
    jsonResponse(edit({ status: 'done', progress: 1 })),
  )
  await user.click(screen.getByRole('button', { name: 'Сделать видео' }))

  expect(await findOpenedJob('edit1')).toBeInTheDocument()
  const [url, init] = editFetch.mock.calls[0] ?? []
  expect(url).toBe('/api/edits')
  const body = init?.body as FormData
  expect(body.get('source_job')).toBe('yt1')
  expect(body.get('start')).toBe('0')
  expect(body.get('end')).toBe('19')
  expect(body.get('clean')).toBe('true')
  expect(body.get('clean_mode')).toBe('fast')
  expect(body.get('reader')).toBe('rapid')
  expect(body.get('translate_to')).toBe('en')
  expect(body.get('voice')).toBe('chatterbox-male')
})

test('keeps the original sound and no cleaning by default', async () => {
  const user = userEvent.setup()
  stubFetch(jsonResponse(downloaded, 202))
  renderPage(<VideoEditor pollIntervalMs={5} readers={TEXT_READERS} onNew={vi.fn()} />, '/editor')
  await loadVideo(user)
  await user.type(screen.getByLabelText('Начало'), '2')
  await user.type(screen.getByLabelText('Конец'), '8')

  const editFetch = stubFetch(jsonResponse(edit(), 202))
  await user.click(screen.getByRole('button', { name: 'Сделать видео' }))

  const body = editFetch.mock.calls[0]?.[1]?.body as FormData
  expect(body.get('clean')).toBe('false')
  expect(body.has('remove_music')).toBe(false)
  expect(body.has('reader')).toBe(false)
  expect(screen.queryByLabelText('Способ чистки')).not.toBeInTheDocument()
  expect(body.has('voice')).toBe(false)
  expect(body.has('translate_to')).toBe(false)
  expect(screen.queryByLabelText('Голос')).not.toBeInTheDocument()
})

test('turns the new voice off for non-English subtitles', async () => {
  const user = userEvent.setup()
  stubFetch(jsonResponse(downloaded, 202))
  renderPage(<VideoEditor pollIntervalMs={5} readers={TEXT_READERS} onNew={vi.fn()} />, '/editor')
  await loadVideo(user)

  await user.click(screen.getByLabelText('Заменить голос'))
  await user.selectOptions(screen.getByLabelText('Субтитры'), 'ru')

  expect(screen.getByLabelText('Заменить голос')).not.toBeChecked()
  expect(screen.getByLabelText('Заменить голос')).toBeDisabled()
  expect(screen.getByText(/Голоса пока только английские/)).toBeInTheDocument()
})

test('needs a downloaded video before making anything', () => {
  renderPage(<VideoEditor pollIntervalMs={5} readers={TEXT_READERS} onNew={vi.fn()} />, '/editor')
  expect(screen.getByRole('button', { name: 'Загрузить видео' })).toBeDisabled()
  expect(screen.queryByRole('button', { name: 'Сделать видео' })).not.toBeInTheDocument()
})

test('reads own text instead of the speech from the video', async () => {
  const user = userEvent.setup()
  stubFetch(jsonResponse(downloaded, 202))
  renderPage(<VideoEditor pollIntervalMs={5} readers={TEXT_READERS} onNew={vi.fn()} />, '/editor')
  await loadVideo(user)
  await user.type(screen.getByLabelText('Начало'), '2')
  await user.type(screen.getByLabelText('Конец'), '8')
  await user.selectOptions(screen.getByLabelText('Субтитры'), 'ru')

  expect(screen.getByLabelText('Откуда взять текст')).toHaveValue('video')
  await user.selectOptions(screen.getByLabelText('Откуда взять текст'), 'own')

  expect(screen.queryByLabelText('Субтитры')).not.toBeInTheDocument()
  expect(screen.queryByLabelText('Заменить голос')).not.toBeInTheDocument()
  const submit = screen.getByRole('button', { name: 'Сделать видео' })
  expect(submit).toBeDisabled()
  await user.type(screen.getByLabelText('Текст'), ' Stay positive. ')
  await user.selectOptions(screen.getByLabelText('Голос'), 'kokoro-male')

  const editFetch = stubFetch(jsonResponse(edit(), 202))
  await user.click(submit)

  const body = editFetch.mock.calls[0]?.[1]?.body as FormData
  expect(body.get('text')).toBe('Stay positive.')
  expect(body.get('voice')).toBe('kokoro-male')
  expect(body.has('translate_to')).toBe(false)
})

test('does not send own text after switching back to the video speech', async () => {
  const user = userEvent.setup()
  stubFetch(jsonResponse(downloaded, 202))
  renderPage(<VideoEditor pollIntervalMs={5} readers={TEXT_READERS} onNew={vi.fn()} />, '/editor')
  await loadVideo(user)
  await user.type(screen.getByLabelText('Начало'), '2')
  await user.type(screen.getByLabelText('Конец'), '8')
  await user.selectOptions(screen.getByLabelText('Откуда взять текст'), 'own')
  await user.type(screen.getByLabelText('Текст'), 'Stay positive.')
  await user.selectOptions(screen.getByLabelText('Откуда взять текст'), 'video')

  const editFetch = stubFetch(jsonResponse(edit(), 202))
  await user.click(screen.getByRole('button', { name: 'Сделать видео' }))

  const body = editFetch.mock.calls[0]?.[1]?.body as FormData
  expect(body.has('text')).toBe(false)
  expect(body.has('voice')).toBe(false)
})

test('removes the music of the video and remembers the choice', async () => {
  const user = userEvent.setup()
  const saved = edit({
    status: 'done',
    source_job: 'yt1',
    clip_start: 0,
    clip_end: 8,
    remove_music: true,
  })
  const answers: Record<string, Response> = {
    '/api/editor': jsonResponse(saved),
    '/api/brand': jsonResponse(null),
    '/api/jobs/yt1': jsonResponse(downloaded),
    '/api/edits': jsonResponse(edit({ id: 'edit2' }), 202),
  }
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    void init
    const answer = answers[url]
    if (!answer) throw new Error(url)
    return answer.clone()
  })
  vi.stubGlobal('fetch', fetchMock)
  renderPage(<VideoEditor pollIntervalMs={5} readers={TEXT_READERS} onNew={vi.fn()} />, '/editor')

  expect(await screen.findByLabelText('Убрать музыку из видео')).toBeChecked()
  expect(screen.getByText('Из видео убрана')).toBeInTheDocument()
  await user.click(screen.getByLabelText('Заменить голос'))
  expect(screen.queryByLabelText('Убрать музыку из видео')).not.toBeInTheDocument()
  await user.click(screen.getByLabelText('Заменить голос'))
  await user.click(screen.getByRole('button', { name: 'Сделать видео' }))

  expect(await findOpenedJob('edit2')).toBeInTheDocument()
  const sent = fetchMock.mock.calls.find(([url]) => url === '/api/edits')?.[1]?.body as FormData
  expect(sent.get('remove_music')).toBe('true')
})

test('opens the saved reel with all its settings', async () => {
  const user = userEvent.setup()
  const saved = edit({
    status: 'done',
    source_job: 'yt1',
    clip_start: 0,
    clip_end: 130.25,
    clean: true,
    clean_mode: 'best',
    text_reader: 'rapid',
    script: 'Stay positive.',
    text: 'Stay positive.',
    voice: 'chatterbox-male',
    music_name: 'calm.m4a',
    music_volume: 0.3,
    music_start: 65,
    music_end: 107.5,
  })
  const answers: Record<string, Response> = {
    '/api/editor': jsonResponse(saved),
    '/api/brand': jsonResponse(null),
    '/api/jobs/yt1': jsonResponse(downloaded),
    '/api/jobs/edit1/music': new Response('music', { headers: { 'Content-Type': 'audio/mp4' } }),
    '/api/edits': jsonResponse(edit({ id: 'edit2' }), 202),
  }
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    void init
    const answer = answers[url]
    if (!answer) throw new Error(url)
    return answer.clone()
  })
  vi.stubGlobal('fetch', fetchMock)
  renderPage(<VideoEditor pollIntervalMs={5} readers={TEXT_READERS} onNew={vi.fn()} />, '/editor')

  expect(await screen.findByText('Me at the zoo')).toBeInTheDocument()
  expect(await screen.findByText('calm.m4a', { selector: '.youtube__title' })).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Загрузить видео' })).not.toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Последний результат' })).toHaveAttribute(
    'href',
    '/editor/edit1',
  )
  await user.selectOptions(screen.getByLabelText('Голос'), 'kokoro-male')
  await user.click(screen.getByRole('button', { name: 'Сделать видео' }))

  expect(await findOpenedJob('edit2')).toBeInTheDocument()
  const sent = fetchMock.mock.calls.find(([url]) => url === '/api/edits')?.[1]?.body as FormData
  const { music, ...fields } = readForm(sent)
  expect((music as File).name).toBe('calm.m4a')
  expect(fields).toEqual({
    source_job: 'yt1',
    start: '0',
    end: '130.25',
    clean: 'true',
    clean_mode: 'best',
    reader: 'rapid',
    text: 'Stay positive.',
    voice: 'kokoro-male',
    music_volume: '0.3',
    music_start: '65',
    music_end: '107.5',
  })
})

test('takes a video file instead of a link', async () => {
  const user = userEvent.setup()
  const uploaded = { ...downloaded, title: 'IMG_1769' }
  const fetchMock = stubFetch(
    jsonResponse({ ...uploaded, status: 'queued' }, 202),
    jsonResponse(uploaded),
  )
  renderPage(<VideoEditor pollIntervalMs={5} readers={TEXT_READERS} onNew={vi.fn()} />, '/editor')

  const file = new File(['movie'], 'IMG_1769.MOV', { type: 'video/quicktime' })
  await user.upload(screen.getByLabelText('Выбрать файл'), file)

  expect(await screen.findByText('IMG_1769')).toBeInTheDocument()
  expect(screen.getByLabelText('Исходное видео')).toHaveAttribute('src', '/api/jobs/yt1/video')
  const [url, init] = fetchMock.mock.calls[0] ?? []
  expect(url).toBe('/api/sources')
  const body = init?.body as FormData
  expect((body.get('video') as File).name).toBe('IMG_1769.MOV')
})

const savedBrand = {
  name: 'maxuplife',
  place: 'top',
  size: 0.15,
  opacity: 0.9,
  logo_name: 'logo.png',
}

function serveSavedReel(
  brand: typeof savedBrand | null,
  branded = false,
  extra: Parameters<typeof makeJob>[0] = {},
  more: Record<string, () => Response> = {},
) {
  vi.stubGlobal('createImageBitmap', async () => ({ width: 10, height: 10 }))
  const reel = edit({
    status: 'done',
    source_job: 'yt1',
    clip_start: 0,
    clip_end: 8,
    branded,
    ...extra,
  })
  const answers: Record<string, Response> = {
    '/api/editor': jsonResponse(reel),
    '/api/jobs/yt1': jsonResponse(downloaded),
    '/api/brand': jsonResponse(brand),
    '/api/brand/logo': new Response('logo', { headers: { 'Content-Type': 'image/png' } }),
    '/api/edits': jsonResponse(edit({ id: 'edit2' }), 202),
  }
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    void init
    const later = more[url]
    if (later) return later()
    const answer = answers[url]
    if (!answer) throw new Error(url)
    return answer.clone()
  })
  vi.stubGlobal('fetch', fetchMock)
  renderPage(<VideoEditor pollIntervalMs={5} readers={TEXT_READERS} onNew={vi.fn()} />, '/editor')
  return (target: string) =>
    fetchMock.mock.calls
      .filter(([url, init]) => url === target && init)
      .map(([, init]) => init?.body as FormData)
}

test('saves the logo and the name and puts them on the reel', async () => {
  const user = userEvent.setup()
  const sentTo = serveSavedReel(null)
  await screen.findByText('Me at the zoo')
  await user.type(screen.getByLabelText('Имя'), 'maxuplife')
  await user.upload(
    screen.getByLabelText('Загрузить логотип'),
    new File(['logo'], 'mine.png', { type: 'image/png' }),
  )
  await user.selectOptions(await screen.findByLabelText('Место'), 'top-left')
  expect(screen.getByRole('img', { name: 'Как это будет в ролике' })).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Сделать видео' }))

  expect(await findOpenedJob('edit2')).toBeInTheDocument()
  const [saved] = sentTo('/api/brand')
  expect(saved?.get('name')).toBe('maxuplife')
  expect(saved?.get('place')).toBe('top-left')
  expect(saved?.get('logo')).toHaveProperty('name', 'mine.png')
  expect(sentTo('/api/edits')[0]?.get('brand')).toHaveProperty('name', 'brand.png')
})

test('adds the saved brand without saving it again', async () => {
  const user = userEvent.setup()
  const sentTo = serveSavedReel(savedBrand, true)
  await screen.findByText('Me at the zoo')
  expect(await screen.findByLabelText('Имя')).toHaveValue('maxuplife')
  await user.click(screen.getByRole('button', { name: 'Сделать видео' }))

  expect(await findOpenedJob('edit2')).toBeInTheDocument()
  expect(sentTo('/api/brand')).toEqual([])
  expect(sentTo('/api/edits')[0]?.has('brand')).toBe(true)
})

test('leaves the brand out when it is turned off', async () => {
  const user = userEvent.setup()
  const sentTo = serveSavedReel(savedBrand, true)
  await screen.findByText('Me at the zoo')
  await user.click(await screen.findByLabelText('Показывать в ролике'))
  await user.click(screen.getByRole('button', { name: 'Сделать видео' }))

  expect(await findOpenedJob('edit2')).toBeInTheDocument()
  expect(sentTo('/api/edits')[0]?.has('brand')).toBe(false)
})

test('explains a logo that cannot be opened', async () => {
  const user = userEvent.setup()
  serveSavedReel(null)
  await screen.findByText('Me at the zoo')
  vi.stubGlobal('createImageBitmap', async () => {
    throw new Error('broken')
  })
  const broken = new File(['?'], 'mine.png', { type: 'image/png' })
  await user.upload(screen.getByLabelText('Загрузить логотип'), broken)
  expect(await screen.findByRole('alert')).toHaveTextContent('Не удалось открыть логотип')
})

function showWideVideo(player: HTMLElement) {
  Object.defineProperty(player, 'videoWidth', { value: 1920, configurable: true })
  Object.defineProperty(player, 'videoHeight', { value: 1080, configurable: true })
  fireEvent.loadedMetadata(player)
}

test('fills the screen with a zoomed crop and warns about the lost sharpness', async () => {
  const user = userEvent.setup()
  stubFetch(jsonResponse(downloaded, 202))
  renderPage(<VideoEditor pollIntervalMs={5} readers={TEXT_READERS} onNew={vi.fn()} />, '/editor')
  showWideVideo(await loadVideo(user))
  await user.type(screen.getByLabelText('Начало'), '2')
  await user.type(screen.getByLabelText('Конец'), '8')

  expect(screen.getByLabelText('Как поставить видео в кадр')).toHaveValue('fit')
  expect(screen.queryByRole('status')).not.toBeInTheDocument()
  await user.selectOptions(screen.getByLabelText('Как поставить видео в кадр'), 'fill')
  fireEvent.change(screen.getByLabelText('Зум'), { target: { value: '150' } })

  expect(screen.getByRole('status')).toHaveTextContent('остается 405 px')
  expect(screen.getByText('Заполнить экран, 150%')).toBeInTheDocument()
  const editFetch = stubFetch(jsonResponse(edit(), 202))
  await user.click(screen.getByRole('button', { name: 'Сделать видео' }))

  const body = editFetch.mock.calls[0]?.[1]?.body as FormData
  expect(body.get('frame')).toBe('fill')
  expect(body.get('zoom')).toBe('1.5')
  expect(body.has('crop')).toBe(false)
})

test('sends the area of the box moved over the player', async () => {
  const user = userEvent.setup()
  stubFetch(jsonResponse(downloaded, 202))
  renderPage(<VideoEditor pollIntervalMs={5} readers={TEXT_READERS} onNew={vi.fn()} />, '/editor')
  showWideVideo(await loadVideo(user))
  await user.type(screen.getByLabelText('Начало'), '2')
  await user.type(screen.getByLabelText('Конец'), '8')

  expect(screen.queryByRole('group', { name: 'Область кадра' })).not.toBeInTheDocument()
  await user.selectOptions(screen.getByLabelText('Как поставить видео в кадр'), 'manual')
  expect(screen.queryByLabelText('Зум')).not.toBeInTheDocument()
  const area = screen.getByRole('group', { name: 'Область кадра' })
  area.focus()
  await user.keyboard('{ArrowRight}{ArrowRight}')

  const editFetch = stubFetch(jsonResponse(edit(), 202))
  await user.click(screen.getByRole('button', { name: 'Сделать видео' }))

  const body = editFetch.mock.calls[0]?.[1]?.body as FormData
  expect(body.get('frame')).toBe('manual')
  expect(body.has('zoom')).toBe(false)
  const crop = JSON.parse(String(body.get('crop'))) as { x: number; w: number; h: number }
  expect(crop.x + crop.w / 2).toBeCloseTo(0.52)
  expect(crop.h).toBe(1)
})

test('opens the saved reel with its frame', async () => {
  const saved = edit({
    status: 'done',
    source_job: 'yt1',
    clip_start: 0,
    clip_end: 8,
    frame: 'face',
    zoom: 1.25,
  })
  const answers: Record<string, Response> = {
    '/api/editor': jsonResponse(saved),
    '/api/brand': jsonResponse(null),
    '/api/jobs/yt1': jsonResponse(downloaded),
  }
  vi.stubGlobal('fetch', async (url: string) => {
    const answer = answers[url]
    if (!answer) throw new Error(url)
    return answer.clone()
  })
  renderPage(<VideoEditor pollIntervalMs={5} readers={TEXT_READERS} onNew={vi.fn()} />, '/editor')

  expect(await screen.findByLabelText('Как поставить видео в кадр')).toHaveValue('face')
  expect(screen.getByLabelText('Зум')).toHaveValue('125')
  expect(screen.getByText(/самым крупным лицом/)).toBeInTheDocument()
})

test('stops at the start of the piece and moves the controls away for the manual box', async () => {
  const user = userEvent.setup()
  stubFetch(jsonResponse({ ...downloaded, best_height: 2160 }, 202))
  renderPage(<VideoEditor pollIntervalMs={5} readers={TEXT_READERS} onNew={vi.fn()} />, '/editor')
  const player = (await loadVideo(user)) as HTMLVideoElement
  const pause = vi.spyOn(player, 'pause').mockImplementation(() => undefined)
  showWideVideo(player)
  await user.type(screen.getByLabelText('Начало'), '1:39')
  await user.type(screen.getByLabelText('Конец'), '2:11')

  expect(player).toHaveAttribute('controls')
  expect(screen.getByText('Исходник: 1920x1080')).toBeInTheDocument()
  await user.selectOptions(screen.getByLabelText('Как поставить видео в кадр'), 'manual')

  expect(pause).toHaveBeenCalled()
  expect(player.currentTime).toBe(99)
  expect(player).not.toHaveAttribute('controls')
  expect(screen.getByRole('button', { name: 'Пуск' })).toBeInTheDocument()
  expect(screen.getByLabelText('Время в видео')).toBeInTheDocument()
  expect(screen.getByText(/возьмем 2160p/)).toBeInTheDocument()
  expect(document.querySelector('.editor--wide')).not.toBeNull()

  await user.selectOptions(screen.getByLabelText('Как поставить видео в кадр'), 'fill')
  expect(player).toHaveAttribute('controls')
  expect(document.querySelector('.editor--wide')).toBeNull()
})

const SPOKEN = [
  { start: 10, end: 10.4, text: 'so' },
  { start: 10.5, end: 11, text: 'yeah.' },
  { start: 12, end: 12.4, text: 'Life' },
  { start: 12.5, end: 12.9, text: 'is' },
  { start: 13, end: 13.6, text: 'long.' },
  { start: 14, end: 14.3, text: 'You' },
  { start: 14.4, end: 15, text: 'choose!' },
]

function serveSpeech(ready: { done: boolean }) {
  const heardJob = makeJob({
    id: 'sp1',
    kind: 'speech',
    status: 'done',
    progress: 1,
    words: SPOKEN,
    heard: [[0, 600]],
  })
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    void init
    if (url === '/api/text-readers') return jsonResponse(TEXT_READERS)
    if (url === '/api/downloads') return jsonResponse(downloaded, 202)
    if (url === '/api/jobs/yt1') return jsonResponse(downloaded)
    if (url === '/api/speech') return jsonResponse({ ...heardJob, status: 'queued', words: [], heard: [] }, 202)
    if (url === '/api/jobs/sp1') {
      return jsonResponse(ready.done ? heardJob : { ...heardJob, status: 'processing', words: [], heard: [] })
    }
    if (url === '/api/edits') return jsonResponse(edit(), 202)
    throw new Error(url)
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

async function openLongVideo(user: ReturnType<typeof userEvent.setup>) {
  renderPage(<VideoEditor pollIntervalMs={5} readers={TEXT_READERS} onNew={vi.fn()} />, '/editor')
  const player = await loadVideo(user)
  Object.defineProperty(player, 'duration', { value: 600, configurable: true })
  showWideVideo(player)
  return player
}

test('snaps the piece to whole sentences once their text arrives', async () => {
  const user = userEvent.setup()
  const ready = { done: false }
  const fetchMock = serveSpeech(ready)
  await openLongVideo(user)
  await user.type(screen.getByLabelText('Начало'), '12.6')
  await user.type(screen.getByLabelText('Конец'), '14.2')
  expect(await screen.findByText('Текст этого места еще распознается')).toBeInTheDocument()
  expect(screen.getByLabelText('Начало')).toHaveValue('12.6')

  ready.done = true

  expect(await screen.findByLabelText('Текст отрезка')).toBeInTheDocument()
  await waitFor(() => expect(screen.getByLabelText('Начало')).toHaveValue('0:11.8'))
  expect(screen.getByLabelText('Конец')).toHaveValue('0:13.9')
  expect(screen.getByLabelText('По предложениям')).toBeChecked()
  const speechBody = fetchMock.mock.calls.find(([url]) => url === '/api/speech')?.[1]
    ?.body as FormData
  expect(speechBody.get('source_job')).toBe('yt1')
  expect([speechBody.get('start'), speechBody.get('end')]).toEqual(['0', '300'])
  expect(screen.getByRole('button', { name: 'Life' })).toHaveClass('clip-text__word--inside')
  expect(screen.getByRole('button', { name: 'You' })).not.toHaveClass('clip-text__word--inside')
})

test('sets the end on a clicked word and keeps typed times without snapping', async () => {
  const user = userEvent.setup()
  serveSpeech({ done: true })
  await openLongVideo(user)
  await screen.findByText(/Распознаю речь|По предложениям/)
  await user.type(screen.getByLabelText('Начало'), '12.6')
  await user.tab()
  expect(screen.getByLabelText('Начало')).toHaveValue('0:11.8')
  await user.type(screen.getByLabelText('Конец'), '13')
  await user.tab()
  expect(screen.getByLabelText('Конец')).toHaveValue('0:13.9')

  await user.click(screen.getByRole('button', { name: 'You' }))
  await user.click(screen.getByRole('button', { name: 'Закончить здесь' }))
  expect(screen.getByLabelText('Конец')).toHaveValue('0:14.4')

  await user.click(screen.getByLabelText('По предложениям'))
  await user.clear(screen.getByLabelText('Начало'))
  await user.type(screen.getByLabelText('Начало'), '12.6')
  await user.tab()
  expect(screen.getByLabelText('Начало')).toHaveValue('12.6')
})

test('a clicked word moves the player there and its menu closes like a popover', async () => {
  const user = userEvent.setup()
  serveSpeech({ done: true })
  const player = (await openLongVideo(user)) as HTMLVideoElement
  vi.spyOn(player, 'pause').mockImplementation(() => undefined)
  await user.type(screen.getByLabelText('Начало'), '12.6')
  await user.type(screen.getByLabelText('Конец'), '14.2')
  await user.tab()
  expect(player.currentTime).toBeCloseTo(11.8)

  await user.click(await screen.findByRole('button', { name: 'long.' }))
  expect(player.currentTime).toBe(13)
  expect(screen.getByRole('dialog', { name: 'long.' })).toBeInTheDocument()
  await user.keyboard('{Escape}')
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()

  await user.click(screen.getByRole('button', { name: 'Life' }))
  expect(screen.getByRole('dialog', { name: 'Life' })).toBeInTheDocument()
  await user.click(screen.getByLabelText('Текст отрезка').parentElement as HTMLElement)
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()

  await user.click(screen.getByRole('button', { name: 'Life' }))
  await user.click(screen.getByRole('button', { name: 'Начать здесь' }))
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  expect(screen.getByLabelText('Начало')).toHaveValue('0:11.8')
})

test('puts a title on the reel under the logo for its first seconds', async () => {
  const user = userEvent.setup()
  renderHeading.mockClear()
  const sentTo = serveSavedReel(savedBrand, true)
  await screen.findByText('Me at the zoo')
  expect(screen.getByText('Без заголовка')).toBeInTheDocument()
  await user.type(screen.getByLabelText('Текст заголовка'), '  The game of life 🎭 ')
  expect(screen.getByLabelText('Где показать')).toHaveValue('bar')
  await user.selectOptions(screen.getByLabelText('Где показать'), 'center')
  await user.selectOptions(screen.getByLabelText('Цвет'), 'yellow')
  await user.selectOptions(screen.getByLabelText('Сколько показывать'), 'first')
  await user.clear(screen.getByLabelText('Секунд'))
  await user.type(screen.getByLabelText('Секунд'), '2.5')
  expect(screen.getByRole('img', { name: 'Как заголовок будет в ролике' })).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Сделать видео' }))

  expect(await findOpenedJob('edit2')).toBeInTheDocument()
  const body = sentTo('/api/edits')[0]
  const heading = {
    text: 'The game of life 🎭',
    place: 'center',
    size: 'medium',
    color: 'yellow',
    box: true,
    seconds: 2.5,
    band: 0,
    bar: 'dark',
    offset: null,
  }
  expect(JSON.parse(String(body?.get('heading')))).toEqual(heading)
  expect(body?.get('heading_layer')).toHaveProperty('name', 'heading.png')
  expect(renderHeading).toHaveBeenCalledWith(heading, { avoidBottom: 420, videoTop: null })
})

test('opens the saved title and sends none once it is cleared', async () => {
  const user = userEvent.setup()
  const saved: Heading = {
    text: 'Life',
    place: 'top',
    size: 'large',
    color: 'white',
    box: false,
    seconds: null,
    band: 0,
    bar: 'dark',
  }
  const sentTo = serveSavedReel(null, false, { heading: saved })
  expect(await screen.findByLabelText('Текст заголовка')).toHaveValue('Life')
  expect(screen.getByLabelText('Размер текста')).toHaveValue('large')
  expect(screen.getByLabelText('Темная плашка под текстом')).not.toBeChecked()
  await user.clear(screen.getByLabelText('Текст заголовка'))
  await user.click(screen.getByRole('button', { name: 'Сделать видео' }))

  expect(await findOpenedJob('edit2')).toBeInTheDocument()
  expect(sentTo('/api/edits')[0]?.has('heading')).toBe(false)
  expect(sentTo('/api/edits')[0]?.has('heading_layer')).toBe(false)
})

const mine = makeJob({
  id: 'mine1',
  kind: 'download',
  download_mode: 'video',
  status: 'done',
  progress: 1,
  title: 'my take',
})

test('adds my own video before the quote without a crossfade', async () => {
  const user = userEvent.setup()
  const state = { ready: false }
  const sentTo = serveSavedReel(null, false, {}, {
    '/api/sources': () => jsonResponse({ ...mine, status: 'queued' }, 202),
    '/api/jobs/mine1': () => jsonResponse(state.ready ? mine : { ...mine, status: 'processing' }),
  })
  await screen.findByText('Me at the zoo')
  expect(screen.getByText('Не добавлено')).toBeInTheDocument()
  await user.upload(
    screen.getByLabelText('Загрузить свое видео'),
    new File(['video'], 'take.mp4', { type: 'video/mp4' }),
  )
  await waitFor(() => expect(screen.getByRole('button', { name: 'Сделать видео' })).toBeDisabled())
  state.ready = true
  expect(await screen.findByText('my take')).toBeInTheDocument()
  await user.selectOptions(screen.getByLabelText('Куда вставить'), 'start')
  await user.click(screen.getByLabelText('Плавный переход между частями'))
  await user.click(screen.getByRole('button', { name: 'Сделать видео' }))

  expect(await findOpenedJob('edit2')).toBeInTheDocument()
  const body = sentTo('/api/edits')[0]
  expect(body?.get('own_video')).toBe('mine1')
  expect(body?.get('own_place')).toBe('start')
  expect(body?.get('crossfade')).toBe('false')
  expect(sentTo('/api/sources')[0]?.get('video')).toHaveProperty('name', 'take.mp4')
})

test('opens the saved own video and leaves it out once removed', async () => {
  const user = userEvent.setup()
  const sentTo = serveSavedReel(
    null,
    false,
    { own_video: 'mine1', own_place: 'start' },
    { '/api/jobs/mine1': () => jsonResponse(mine) },
  )
  expect(await screen.findByText('my take')).toBeInTheDocument()
  expect(screen.getByLabelText('Куда вставить')).toHaveValue('start')
  await user.click(screen.getByRole('button', { name: 'Убрать' }))
  await user.click(screen.getByRole('button', { name: 'Сделать видео' }))

  expect(await findOpenedJob('edit2')).toBeInTheDocument()
  expect(sentTo('/api/edits')[0]?.has('own_video')).toBe(false)
})

test('trims my own video and adds up the length of the whole reel', async () => {
  const user = userEvent.setup()
  const sentTo = serveSavedReel(
    null,
    false,
    { own_video: 'mine1', clip_end: 58 },
    {
      '/api/jobs/mine1': () => jsonResponse(mine),
      '/api/speech': () => jsonResponse(makeJob({ id: 'sp9', kind: 'speech', status: 'failed' }), 202),
    },
  )
  const ownPlayer = await screen.findByLabelText('Мое видео')
  Object.defineProperty(ownPlayer, 'duration', { value: 35, configurable: true })
  fireEvent.loadedMetadata(ownPlayer)
  expect(screen.getByText(/Итого: 92\.8 с\. Это больше 60 секунд/)).toBeInTheDocument()

  await user.type(screen.getByLabelText('Начало (Мое видео)'), '3')
  await user.type(screen.getByLabelText('Конец (Мое видео)'), '15')
  expect(screen.getByText(/Итого: 69\.8 с/)).toBeInTheDocument()
  const quoteEnd = screen.getByRole('textbox', { name: 'Конец' })
  await user.clear(quoteEnd)
  await user.type(quoteEnd, '30')
  expect(screen.getByText('Итого: 41.8 с')).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Сделать видео' }))

  expect(await findOpenedJob('edit2')).toBeInTheDocument()
  const body = sentTo('/api/edits')[0]
  expect(body?.get('own_start')).toBe('3')
  expect(body?.get('own_end')).toBe('15')
})

test('a title bar by default pushes the brand down and crops for the area below it', async () => {
  const user = userEvent.setup()
  const render = vi.fn(async () => new File(['layer'], 'brand.png', { type: 'image/png' }))
  const brandModule = await import('../brand')
  vi.spyOn(brandModule, 'renderBrand').mockImplementation(render)
  const sentTo = serveSavedReel(savedBrand, true)
  await screen.findByText('Me at the zoo')
  await user.type(screen.getByLabelText('Текст заголовка'), 'Let them')
  await user.selectOptions(screen.getByLabelText('Фон полосы'), 'blur')
  expect(screen.queryByLabelText('Высота заголовка')).not.toBeInTheDocument()
  expect(screen.queryByLabelText('Сколько показывать')).not.toBeInTheDocument()
  const player = screen.getByLabelText('Исходное видео')
  showWideVideo(player)
  await user.selectOptions(screen.getByLabelText('Как поставить видео в кадр'), 'fill')
  expect(screen.getByRole('status')).toHaveTextContent('остается 715 px')
  await user.click(screen.getByRole('button', { name: 'Сделать видео' }))

  expect(await findOpenedJob('edit2')).toBeInTheDocument()
  const heading = JSON.parse(String(sentTo('/api/edits')[0]?.get('heading')))
  expect(heading).toMatchObject({ place: 'bar', band: 288, bar: 'blur', seconds: null })
  expect(render).toHaveBeenCalledWith(expect.anything(), expect.anything(), 288)
})

test('the height slider moves a title laid over the video', async () => {
  const user = userEvent.setup()
  const sentTo = serveSavedReel(null)
  await screen.findByText('Me at the zoo')
  await user.type(screen.getByLabelText('Текст заголовка'), 'Let them')
  await user.selectOptions(screen.getByLabelText('Где показать'), 'top')
  expect(screen.getByLabelText('Высота заголовка')).toHaveValue('0')
  fireEvent.change(screen.getByLabelText('Высота заголовка'), { target: { value: '30' } })
  await user.click(screen.getByRole('button', { name: 'Сделать видео' }))

  expect(await findOpenedJob('edit2')).toBeInTheDocument()
  const heading = JSON.parse(String(sentTo('/api/edits')[0]?.get('heading')))
  expect(heading).toMatchObject({ place: 'top', offset: 0.3, band: 0 })
})
