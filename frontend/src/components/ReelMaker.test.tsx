import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, test } from 'vitest'
import { findOpenedJob, renderPage } from '../test/router'
import { jsonResponse, loadFromYoutube, makeJob, stubFetch, youtubeResponses } from '../test/fakes'
import { ReelMaker } from './ReelMaker'

const video = () => new File(['data'], 'clip.MOV', { type: 'video/quicktime' })
const photo = () => new File(['img'], 'face.jpg', { type: 'image/jpeg' })

const reel = (overrides: Parameters<typeof makeJob>[0] = {}) =>
  makeJob({ kind: 'reel', language: 'en', ...overrides })

test('uploads a video and a photo, then shows the finished reel', async () => {
  const user = userEvent.setup()
  const fetchMock = stubFetch(
    jsonResponse(reel(), 202),
    jsonResponse(reel({ status: 'done', progress: 1, text: 'Hello' })),
  )
  renderPage(<ReelMaker pollIntervalMs={5} />, '/reel')

  const submit = screen.getByRole('button', { name: 'Сделать ролик' })
  expect(submit).toBeDisabled()
  await user.upload(screen.getByLabelText('Видео для ролика'), video())
  expect(submit).toBeDisabled()
  await user.upload(screen.getByLabelText('Фото для ролика'), photo())
  await user.click(submit)

  expect(await findOpenedJob('job1')).toBeInTheDocument()

  const [url, init] = fetchMock.mock.calls[0] ?? []
  expect(url).toBe('/api/reels')
  const body = init?.body as FormData
  expect((body.get('video') as File).name).toBe('clip.MOV')
  expect((body.get('image') as File).name).toBe('face.jpg')
  expect(body.has('translate_to')).toBe(false)
  expect(screen.queryByLabelText('Язык')).not.toBeInTheDocument()
})

test('shows the error when the upload is rejected', async () => {
  const user = userEvent.setup()
  stubFetch(jsonResponse({ detail: 'Не удалось собрать ролик' }, 422))
  renderPage(<ReelMaker pollIntervalMs={5} />, '/reel')

  await user.upload(screen.getByLabelText('Видео для ролика'), video())
  await user.upload(screen.getByLabelText('Фото для ролика'), photo())
  await user.click(screen.getByRole('button', { name: 'Сделать ролик' }))

  expect(await screen.findByRole('alert')).toHaveTextContent('Не удалось собрать ролик')
  expect(screen.getByRole('button', { name: 'Сделать ролик' })).toBeEnabled()
})

test('takes the video from a YouTube link', async () => {
  const user = userEvent.setup()
  stubFetch(...youtubeResponses('Me at the zoo'))
  renderPage(<ReelMaker pollIntervalMs={5} />, '/reel')

  await loadFromYoutube(user)

  expect(await screen.findByText('Me at the zoo.mp4')).toBeInTheDocument()
})
