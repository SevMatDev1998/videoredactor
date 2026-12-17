import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, test } from 'vitest'
import { jsonResponse, makeJob, stubFetch } from '../test/fakes'
import { findOpenedJob, renderPage } from '../test/router'
import { SplitResult } from './SplitResult'
import { VoiceSplitter } from './VoiceSplitter'

const split = (mode: 'video' | 'audio') =>
  makeJob({ kind: 'split', status: 'done', progress: 1, download_mode: mode, title: 'Talk' })

test('sends the chosen file to be split', async () => {
  const user = userEvent.setup()
  const fetchMock = stubFetch(jsonResponse(makeJob({ kind: 'split' }), 202))
  renderPage(<VoiceSplitter />)
  expect(screen.getByRole('button', { name: 'Разделить' })).toBeDisabled()

  const file = new File(['data'], 'talk.mp4', { type: 'video/mp4' })
  await user.upload(screen.getByLabelText('Файл для разделения звука'), file)
  await user.click(screen.getByRole('button', { name: 'Разделить' }))

  expect(await findOpenedJob('job1')).toBeInTheDocument()
  const [url, init] = fetchMock.mock.calls[0] ?? []
  const body = init?.body as FormData
  expect(url).toBe('/api/splits')
  expect(body.get('file')).toBeInstanceOf(File)
})

test('shows why the file was refused', async () => {
  const user = userEvent.setup()
  stubFetch(jsonResponse({ detail: 'Файл больше 500 МБ' }, 413))
  renderPage(<VoiceSplitter />)

  await user.upload(
    screen.getByLabelText('Файл для разделения звука'),
    new File(['data'], 'talk.mp4', { type: 'video/mp4' }),
  )
  await user.click(screen.getByRole('button', { name: 'Разделить' }))

  expect(await screen.findByRole('alert')).toHaveTextContent('Файл больше 500 МБ')
})

test('a video gives speech, music and the video without music', () => {
  render(<SplitResult job={split('video')} />)
  const href = (name: string) => screen.getByRole('link', { name }).getAttribute('href')
  expect(href('Скачать речь')).toBe('/api/jobs/job1/tracks/voice')
  expect(href('Скачать музыку')).toBe('/api/jobs/job1/tracks/music')
  expect(href('Скачать видео без музыки')).toBe('/api/jobs/job1/video')
})

test('an audio file gives no video', () => {
  render(<SplitResult job={split('audio')} />)
  expect(screen.getByLabelText('Речь')).toBeInTheDocument()
  expect(screen.queryByText('Видео без музыки')).not.toBeInTheDocument()
})
