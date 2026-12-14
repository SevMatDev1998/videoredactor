import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, test, vi } from 'vitest'
import { jsonResponse, makeJob, stubFetch } from '../test/fakes'
import { YoutubeDownloader } from './YoutubeDownloader'

const URL_TEXT = 'https://youtu.be/jNQXAC9IVRw'

const download = (overrides: Parameters<typeof makeJob>[0] = {}) =>
  makeJob({ kind: 'download', download_mode: 'video', source_url: URL_TEXT, ...overrides })

test('downloads a video, offers the file and a clip from it', async () => {
  const user = userEvent.setup()
  const done = download({ status: 'done', progress: 1, title: 'Me at the zoo' })
  const fetchMock = stubFetch(jsonResponse(download(), 202), jsonResponse(done))
  const onMakeClip = vi.fn()
  render(<YoutubeDownloader pollIntervalMs={5} onMakeClip={onMakeClip} />)

  await user.type(screen.getByLabelText('Ссылка на видео'), URL_TEXT)
  await user.click(screen.getByRole('button', { name: 'Скачать' }))

  const link = await screen.findByRole('link', { name: 'Сохранить файл' })
  expect(link).toHaveAttribute('href', '/api/jobs/job1/video')
  expect(screen.getByText('Me at the zoo')).toBeInTheDocument()
  expect(screen.getByLabelText('Скачанное видео')).toHaveAttribute('src', '/api/jobs/job1/video')

  const [url, init] = fetchMock.mock.calls[0] ?? []
  expect(url).toBe('/api/downloads')
  const body = init?.body as FormData
  expect(body.get('url')).toBe(URL_TEXT)
  expect(body.get('mode')).toBe('video')

  await user.click(screen.getByRole('button', { name: 'Сделать отрывок' }))
  expect(onMakeClip).toHaveBeenCalledWith(done)
})

test('downloads only the sound without offering a clip', async () => {
  const user = userEvent.setup()
  const done = download({ download_mode: 'audio', status: 'done', progress: 1, title: 'Zoo' })
  const fetchMock = stubFetch(
    jsonResponse(download({ download_mode: 'audio' }), 202),
    jsonResponse(done),
  )
  render(<YoutubeDownloader pollIntervalMs={5} onMakeClip={vi.fn()} />)

  await user.type(screen.getByLabelText('Ссылка на видео'), URL_TEXT)
  await user.selectOptions(screen.getByLabelText('Что скачать'), 'audio')
  await user.click(screen.getByRole('button', { name: 'Скачать' }))

  await screen.findByRole('link', { name: 'Сохранить файл' })
  expect(screen.getByLabelText('Скачанный звук')).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Сделать отрывок' })).not.toBeInTheDocument()
  const body = fetchMock.mock.calls[0]?.[1]?.body as FormData
  expect(body.get('mode')).toBe('audio')
})

test('keeps the button off until a link is typed', () => {
  render(<YoutubeDownloader pollIntervalMs={5} onMakeClip={vi.fn()} />)
  expect(screen.getByRole('button', { name: 'Скачать' })).toBeDisabled()
})

test('shows why the server refused the link', async () => {
  const user = userEvent.setup()
  stubFetch(jsonResponse({ detail: 'Нужна ссылка на YouTube или Instagram' }, 422))
  render(<YoutubeDownloader pollIntervalMs={5} onMakeClip={vi.fn()} />)

  await user.type(screen.getByLabelText('Ссылка на видео'), 'https://vimeo.com/1')
  await user.click(screen.getByRole('button', { name: 'Скачать' }))

  expect(await screen.findByRole('alert')).toHaveTextContent(
    'Нужна ссылка на YouTube или Instagram',
  )
})
