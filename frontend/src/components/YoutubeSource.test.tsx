import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, test, vi } from 'vitest'
import { jsonResponse, makeJob, stubFetch } from '../test/fakes'
import { YoutubeSource } from './YoutubeSource'

const URL_TEXT = 'https://youtu.be/jNQXAC9IVRw'

const download = (overrides: Parameters<typeof makeJob>[0] = {}) =>
  makeJob({ id: 'yt1', kind: 'download', download_mode: 'video', ...overrides })

test('downloads a YouTube video and hands it over as a file', async () => {
  const user = userEvent.setup()
  const fetchMock = stubFetch(
    jsonResponse(download(), 202),
    jsonResponse(download({ status: 'done', progress: 1, title: 'Me at the zoo' })),
    new Response('movie'),
  )
  const onFile = vi.fn()
  render(<YoutubeSource mode="video" disabled={false} onFile={onFile} pollIntervalMs={5} />)

  await user.type(screen.getByLabelText('Ссылка на видео'), URL_TEXT)
  await user.click(screen.getByRole('button', { name: 'Загрузить по ссылке' }))

  await waitFor(() => expect(onFile).toHaveBeenCalledOnce())
  const file = onFile.mock.calls[0]?.[0] as File
  expect(file.name).toBe('Me at the zoo.mp4')
  expect(file.type).toBe('video/mp4')
  expect(await file.text()).toBe('movie')
  const body = fetchMock.mock.calls[0]?.[1]?.body as FormData
  expect(body.get('url')).toBe(URL_TEXT)
  expect(body.get('mode')).toBe('video')
  expect(fetchMock.mock.calls.at(-1)?.[0]).toBe('/api/jobs/yt1/video')
})

test('downloads only the sound when the page needs audio', async () => {
  const user = userEvent.setup()
  const fetchMock = stubFetch(
    jsonResponse(download({ download_mode: 'audio' }), 202),
    jsonResponse(download({ download_mode: 'audio', status: 'done', progress: 1, title: 'Zoo' })),
    new Response('sound'),
  )
  const onFile = vi.fn()
  render(<YoutubeSource mode="audio" disabled={false} onFile={onFile} pollIntervalMs={5} />)

  await user.type(screen.getByLabelText('Ссылка на видео'), URL_TEXT)
  await user.click(screen.getByRole('button', { name: 'Загрузить по ссылке' }))

  await waitFor(() => expect(onFile).toHaveBeenCalledOnce())
  expect(onFile).toHaveBeenCalledWith(expect.objectContaining({ name: 'Zoo.m4a' }))
  const body = fetchMock.mock.calls[0]?.[1]?.body as FormData
  expect(body.get('mode')).toBe('audio')
})

test('shows why the download failed', async () => {
  const user = userEvent.setup()
  stubFetch(jsonResponse({ detail: 'Нужна ссылка на YouTube или Instagram' }, 422))
  render(<YoutubeSource mode="video" disabled={false} onFile={vi.fn()} pollIntervalMs={5} />)

  await user.type(screen.getByLabelText('Ссылка на видео'), 'https://vimeo.com/1')
  await user.click(screen.getByRole('button', { name: 'Загрузить по ссылке' }))

  expect(await screen.findByRole('alert')).toHaveTextContent(
    'Нужна ссылка на YouTube или Instagram',
  )
})

test('keeps the button off until a link is typed', () => {
  render(<YoutubeSource mode="video" disabled={false} onFile={vi.fn()} pollIntervalMs={5} />)
  expect(screen.getByRole('button', { name: 'Загрузить по ссылке' })).toBeDisabled()
})
