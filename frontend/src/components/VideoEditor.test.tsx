import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, test } from 'vitest'
import { findOpenedJob, renderPage } from '../test/router'
import { TEXT_READERS, jsonResponse, makeJob, stubFetch } from '../test/fakes'
import { VideoEditor } from './VideoEditor'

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
  renderPage(<VideoEditor pollIntervalMs={5} readers={TEXT_READERS} />, '/editor')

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
  renderPage(<VideoEditor pollIntervalMs={5} readers={TEXT_READERS} />, '/editor')
  await loadVideo(user)
  await user.type(screen.getByLabelText('Начало'), '2')
  await user.type(screen.getByLabelText('Конец'), '8')

  const editFetch = stubFetch(jsonResponse(edit(), 202))
  await user.click(screen.getByRole('button', { name: 'Сделать видео' }))

  const body = editFetch.mock.calls[0]?.[1]?.body as FormData
  expect(body.get('clean')).toBe('false')
  expect(body.has('reader')).toBe(false)
  expect(screen.queryByLabelText('Способ чистки')).not.toBeInTheDocument()
  expect(body.has('voice')).toBe(false)
  expect(body.has('translate_to')).toBe(false)
  expect(screen.queryByLabelText('Голос')).not.toBeInTheDocument()
})

test('turns the new voice off for non-English subtitles', async () => {
  const user = userEvent.setup()
  stubFetch(jsonResponse(downloaded, 202))
  renderPage(<VideoEditor pollIntervalMs={5} readers={TEXT_READERS} />, '/editor')
  await loadVideo(user)

  await user.click(screen.getByLabelText('Заменить голос'))
  await user.selectOptions(screen.getByLabelText('Субтитры'), 'ru')

  expect(screen.getByLabelText('Заменить голос')).not.toBeChecked()
  expect(screen.getByLabelText('Заменить голос')).toBeDisabled()
  expect(screen.getByText(/Голоса пока только английские/)).toBeInTheDocument()
})

test('needs a downloaded video before making anything', () => {
  renderPage(<VideoEditor pollIntervalMs={5} readers={TEXT_READERS} />, '/editor')
  expect(screen.getByRole('button', { name: 'Загрузить видео' })).toBeDisabled()
  expect(screen.queryByRole('button', { name: 'Сделать видео' })).not.toBeInTheDocument()
})
