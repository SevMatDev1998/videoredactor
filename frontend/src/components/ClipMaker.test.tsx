import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, expect, test, vi } from 'vitest'
import { findOpenedJob, renderPage } from '../test/router'
import { jsonResponse, loadFromYoutube, makeJob, stubFetch, youtubeResponses } from '../test/fakes'
import { ClipMaker } from './ClipMaker'

const video = () => new File(['data'], 'long.MOV', { type: 'video/quicktime' })

const clip = (overrides: Parameters<typeof makeJob>[0] = {}) =>
  makeJob({ kind: 'clip', language: 'en', clip_start: 75, clip_end: 120, ...overrides })

beforeEach(() => {
  URL.createObjectURL = vi.fn(() => 'blob:source')
  URL.revokeObjectURL = vi.fn()
})

test('cuts the chosen piece and shows the finished clip', async () => {
  const user = userEvent.setup()
  const fetchMock = stubFetch(
    jsonResponse(clip(), 202),
    jsonResponse(clip({ status: 'done', progress: 1 })),
  )
  renderPage(<ClipMaker pollIntervalMs={5} />, '/clip')

  await user.upload(screen.getByLabelText('Видео для отрывка'), video())
  expect(screen.getByLabelText('Исходное видео')).toHaveAttribute('src', 'blob:source')
  await user.type(screen.getByLabelText('Начало'), '1:15')
  await user.type(screen.getByLabelText('Конец'), '2:00')
  await user.selectOptions(screen.getByLabelText('Субтитры'), 'ru')
  await user.upload(
    screen.getByLabelText('Фоновая музыка'),
    new File(['mp3'], 'calm.mp3', { type: 'audio/mpeg' }),
  )
  expect(screen.getByText('Длина отрывка: 45 с')).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Сделать отрывок' }))

  expect(await findOpenedJob('job1')).toBeInTheDocument()

  const [url, init] = fetchMock.mock.calls[0] ?? []
  expect(url).toBe('/api/clips')
  const body = init?.body as FormData
  expect(body.get('start')).toBe('75')
  expect(body.get('end')).toBe('120')
  expect(body.get('translate_to')).toBe('ru')
  expect((body.get('music') as File).name).toBe('calm.mp3')
  expect(body.get('music_volume')).toBe('0.15')
  expect(body.has('language')).toBe(false)
  expect((body.get('video') as File).name).toBe('long.MOV')
})

test('takes start and end from the playing video', async () => {
  const user = userEvent.setup()
  renderPage(<ClipMaker pollIntervalMs={5} />, '/clip')
  await user.upload(screen.getByLabelText('Видео для отрывка'), video())
  const player = screen.getByLabelText('Исходное видео') as HTMLVideoElement

  Object.defineProperty(player, 'currentTime', { value: 62.4, configurable: true })
  await user.click(screen.getByRole('button', { name: 'Начало отсюда' }))
  Object.defineProperty(player, 'currentTime', { value: 90, configurable: true })
  await user.click(screen.getByRole('button', { name: 'Конец здесь' }))

  expect(screen.getByLabelText('Начало')).toHaveValue('1:02.4')
  expect(screen.getByLabelText('Конец')).toHaveValue('1:30')
})

test('explains a wrong range and blocks the button', async () => {
  const user = userEvent.setup()
  renderPage(<ClipMaker pollIntervalMs={5} />, '/clip')
  await user.upload(screen.getByLabelText('Видео для отрывка'), video())
  await user.type(screen.getByLabelText('Начало'), '50')
  await user.type(screen.getByLabelText('Конец'), '40')

  expect(screen.getByText('Конец должен быть позже начала')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Сделать отрывок' })).toBeDisabled()
})

test('allows long pieces', async () => {
  const user = userEvent.setup()
  renderPage(<ClipMaker pollIntervalMs={5} />, '/clip')
  await user.upload(screen.getByLabelText('Видео для отрывка'), video())
  await user.type(screen.getByLabelText('Начало'), '0')
  await user.type(screen.getByLabelText('Конец'), '1:00:00')

  expect(screen.getByText('Длина отрывка: 3600 с')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Сделать отрывок' })).toBeEnabled()
})

test('cuts a piece from a video downloaded from YouTube without uploading it', async () => {
  const user = userEvent.setup()
  const fetchMock = stubFetch(jsonResponse(clip(), 202))
  const downloaded = makeJob({
    id: 'yt1',
    kind: 'download',
    download_mode: 'video',
    status: 'done',
    title: 'Me at the zoo',
  })
  renderPage(<ClipMaker pollIntervalMs={5} downloaded={downloaded} />, '/clip')

  expect(screen.getByText('Me at the zoo')).toBeInTheDocument()
  expect(screen.getByLabelText('Исходное видео')).toHaveAttribute('src', '/api/jobs/yt1/video')
  await user.type(screen.getByLabelText('Начало'), '1')
  await user.type(screen.getByLabelText('Конец'), '5')
  await user.click(screen.getByRole('button', { name: 'Сделать отрывок' }))

  const body = fetchMock.mock.calls[0]?.[1]?.body as FormData
  expect(body.get('source_job')).toBe('yt1')
  expect(body.has('video')).toBe(false)
})

test('takes the whole video with one button', async () => {
  const user = userEvent.setup()
  renderPage(<ClipMaker pollIntervalMs={5} />, '/clip')
  await user.upload(screen.getByLabelText('Видео для отрывка'), video())
  const player = screen.getByLabelText('Исходное видео') as HTMLVideoElement
  Object.defineProperty(player, 'duration', { value: 57.3, configurable: true })

  await user.click(screen.getByRole('button', { name: 'Все видео' }))

  expect(screen.getByLabelText('Начало')).toHaveValue('0:00')
  expect(screen.getByLabelText('Конец')).toHaveValue('0:57.3')
  expect(screen.getByRole('button', { name: 'Сделать отрывок' })).toBeEnabled()
})

test('takes the video from a YouTube link', async () => {
  const user = userEvent.setup()
  stubFetch(...youtubeResponses('Me at the zoo'))
  renderPage(<ClipMaker pollIntervalMs={5} />, '/clip')

  await loadFromYoutube(user)

  expect(await screen.findByText('Me at the zoo.mp4')).toBeInTheDocument()
  expect(screen.getByLabelText('Исходное видео')).toHaveAttribute('src', 'blob:source')
})
