import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, expect, test, vi } from 'vitest'
import type { Job, Region } from '../api/client'
import { findOpenedJob, renderPage } from '../test/router'
import {
  TEXT_READERS,
  jsonResponse,
  loadFromYoutube,
  makeJob,
  stubFetch,
  youtubeResponses,
} from '../test/fakes'
import { VideoCleaner } from './VideoCleaner'

const video = () => new File(['data'], 'story.MOV', { type: 'video/quicktime' })

const logo = {
  kind: 'logo',
  x: 0,
  y: 0,
  w: 0.27,
  h: 0.1,
  start: 0,
  end: 19,
  text: '@zoo',
  parts: [],
} as Region
const title = {
  kind: 'text',
  x: 0.05,
  y: 0.86,
  w: 0.47,
  h: 0.08,
  start: 2.5,
  end: 9,
  text: 'SUBSCRIBE NOW',
  parts: [],
} as Region

const scan = (overrides: Partial<Job> = {}) => makeJob({ id: 'scan1', kind: 'scan', ...overrides })
const cleanup = (overrides: Partial<Job> = {}) =>
  makeJob({ id: 'clean1', kind: 'cleanup', ...overrides })

beforeEach(() => {
  URL.createObjectURL = vi.fn(() => 'blob:story')
  URL.revokeObjectURL = vi.fn()
})

test('finds text and logos, then removes only the ticked ones', async () => {
  const user = userEvent.setup()
  stubFetch(
    jsonResponse(scan(), 202),
    jsonResponse(scan({ status: 'done', progress: 1, regions: [logo, title] })),
  )
  renderPage(<VideoCleaner pollIntervalMs={5} readers={TEXT_READERS} />, '/cleanup')

  await user.upload(screen.getByLabelText('Видео для чистки'), video())
  expect(screen.getByLabelText('Исходное видео')).toHaveAttribute('src', 'blob:story')
  await user.click(screen.getByRole('button', { name: 'Найти текст и лого' }))

  const found = await screen.findByRole('group', { name: 'Что нашлось' })
  const logoBox = within(found).getByRole('checkbox', { name: 'Лого "@zoo", все видео' })
  const titleBox = within(found).getByRole('checkbox', {
    name: 'Текст "SUBSCRIBE NOW", 0:02.5 - 0:09',
  })
  expect(logoBox).toBeChecked()
  expect(titleBox).toBeChecked()

  const cleanupFetch = stubFetch(
    jsonResponse(cleanup(), 202),
    jsonResponse(cleanup({ status: 'done', progress: 1 })),
  )
  await user.click(titleBox)
  await user.click(screen.getByRole('button', { name: 'Убрать отмеченное' }))

  expect(await findOpenedJob('clean1')).toBeInTheDocument()
  const [url, init] = cleanupFetch.mock.calls[0] ?? []
  expect(url).toBe('/api/cleanups')
  const body = init?.body as FormData
  expect(body.get('source_job')).toBe('scan1')
  expect(JSON.parse(body.get('regions') as string)).toEqual([logo])
  expect(body.get('mode')).toBe('quality')
})

test('marks found places on the player', async () => {
  const user = userEvent.setup()
  stubFetch(
    jsonResponse(scan(), 202),
    jsonResponse(scan({ status: 'done', progress: 1, regions: [logo] })),
  )
  renderPage(<VideoCleaner pollIntervalMs={5} readers={TEXT_READERS} />, '/cleanup')
  await user.upload(screen.getByLabelText('Видео для чистки'), video())
  await user.click(screen.getByRole('button', { name: 'Найти текст и лого' }))
  await screen.findByRole('group', { name: 'Что нашлось' })

  const mark = screen.getByTestId('cleanup-mark')
  expect(mark).toHaveStyle({ left: '0%', top: '0%', width: '27%', height: '10%' })
})

test('says when nothing was found', async () => {
  const user = userEvent.setup()
  stubFetch(jsonResponse(scan(), 202), jsonResponse(scan({ status: 'done', progress: 1 })))
  renderPage(<VideoCleaner pollIntervalMs={5} readers={TEXT_READERS} />, '/cleanup')
  await user.upload(screen.getByLabelText('Видео для чистки'), video())
  await user.click(screen.getByRole('button', { name: 'Найти текст и лого' }))

  expect(await screen.findByText('Текст и лого не нашлись')).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Убрать отмеченное' })).not.toBeInTheDocument()
})

test('keeps the search button off until a video is chosen', () => {
  renderPage(<VideoCleaner pollIntervalMs={5} readers={TEXT_READERS} />, '/cleanup')
  expect(screen.getByRole('button', { name: 'Найти текст и лого' })).toBeDisabled()
})

test('can clean fast instead of with the neural painter', async () => {
  const user = userEvent.setup()
  stubFetch(
    jsonResponse(scan(), 202),
    jsonResponse(scan({ status: 'done', progress: 1, regions: [logo] })),
  )
  renderPage(<VideoCleaner pollIntervalMs={5} readers={TEXT_READERS} />, '/cleanup')
  await user.upload(screen.getByLabelText('Видео для чистки'), video())
  await user.click(screen.getByRole('button', { name: 'Найти текст и лого' }))
  await screen.findByRole('group', { name: 'Что нашлось' })

  expect(screen.getByLabelText('Способ чистки')).toHaveValue('quality')
  await user.selectOptions(screen.getByLabelText('Способ чистки'), 'fast')
  const cleanupFetch = stubFetch(jsonResponse(cleanup(), 202))
  await user.click(screen.getByRole('button', { name: 'Убрать отмеченное' }))

  const body = cleanupFetch.mock.calls[0]?.[1]?.body as FormData
  expect(body.get('mode')).toBe('fast')
})

test('picks the best mode before searching so the search looks closer', async () => {
  const user = userEvent.setup()
  const scanFetch = stubFetch(
    jsonResponse(scan(), 202),
    jsonResponse(scan({ status: 'done', progress: 1, regions: [logo] })),
  )
  renderPage(<VideoCleaner pollIntervalMs={5} readers={TEXT_READERS} />, '/cleanup')
  await user.upload(screen.getByLabelText('Видео для чистки'), video())
  await user.selectOptions(screen.getByLabelText('Способ чистки'), 'best')
  await user.click(screen.getByRole('button', { name: 'Найти текст и лого' }))
  await screen.findByRole('group', { name: 'Что нашлось' })

  const scanBody = scanFetch.mock.calls[0]?.[1]?.body as FormData
  expect(scanBody.get('mode')).toBe('best')
  const cleanupFetch = stubFetch(jsonResponse(cleanup(), 202))
  await user.click(screen.getByRole('button', { name: 'Убрать отмеченное' }))

  const body = cleanupFetch.mock.calls[0]?.[1]?.body as FormData
  expect(body.get('mode')).toBe('best')
})

test('takes the video from a YouTube link', async () => {
  const user = userEvent.setup()
  stubFetch(...youtubeResponses('Me at the zoo'))
  renderPage(<VideoCleaner pollIntervalMs={5} readers={TEXT_READERS} />, '/cleanup')

  await loadFromYoutube(user)

  expect(await screen.findByText('Me at the zoo.mp4')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Найти текст и лого' })).toBeEnabled()
})

test('searches with the chosen text reader to compare them', async () => {
  const user = userEvent.setup()
  const scanFetch = stubFetch(jsonResponse(scan(), 202))
  renderPage(<VideoCleaner pollIntervalMs={5} readers={TEXT_READERS} />, '/cleanup')
  await user.upload(screen.getByLabelText('Видео для чистки'), video())

  expect(screen.getByLabelText('Чем искать текст')).toHaveValue('vision')
  await user.selectOptions(screen.getByLabelText('Чем искать текст'), 'rapid')
  await user.click(screen.getByRole('button', { name: 'Найти текст и лого' }))

  const body = scanFetch.mock.calls[0]?.[1]?.body as FormData
  expect(body.get('reader')).toBe('rapid')
})

test('hides the reader choice when the server has only one', async () => {
  const user = userEvent.setup()
  const scanFetch = stubFetch(jsonResponse(scan(), 202))
  renderPage(<VideoCleaner pollIntervalMs={5} readers={['rapid']} />, '/cleanup')
  await user.upload(screen.getByLabelText('Видео для чистки'), video())

  expect(screen.queryByLabelText('Чем искать текст')).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Найти текст и лого' }))

  const body = scanFetch.mock.calls[0]?.[1]?.body as FormData
  expect(body.get('reader')).toBe('rapid')
})
