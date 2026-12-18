import { fireEvent, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, expect, test, vi } from 'vitest'
import { findOpenedJob, renderPage } from '../test/router'
import { jsonResponse, makeJob, stubFetch } from '../test/fakes'
import { VoiceoverMaker } from './VoiceoverMaker'

const picture = () => new File(['img'], 'quote.jpg', { type: 'image/jpeg' })
const movie = (name: string) => new File(['mp4'], name, { type: 'video/mp4' })

const voiceover = (overrides: Parameters<typeof makeJob>[0] = {}) =>
  makeJob({ kind: 'voiceover', language: 'en', voice: 'chatterbox-male', ...overrides })

const sentBody = (fetchMock: ReturnType<typeof stubFetch>) =>
  fetchMock.mock.calls[0]?.[1]?.body as FormData

const readText = async (user: ReturnType<typeof userEvent.setup>) => {
  await user.selectOptions(screen.getByLabelText('Откуда звук'), 'text')
}

beforeEach(() => {
  URL.createObjectURL = vi.fn(() => 'blob:background')
  URL.revokeObjectURL = vi.fn()
})

test('takes a piece of one video and the sound of another, with captions', async () => {
  const user = userEvent.setup()
  const fetchMock = stubFetch(jsonResponse(voiceover(), 202))
  renderPage(<VoiceoverMaker />, '/voiceover')

  expect(screen.getByLabelText('Откуда звук')).toHaveValue('sound')
  await user.upload(screen.getByLabelText('Фон для ролика'), movie('city.mp4'))
  await user.type(screen.getByLabelText('Начало'), '0:02')
  await user.type(screen.getByLabelText('Конец'), '0:05')
  const submit = screen.getByRole('button', { name: 'Сделать видео' })
  expect(submit).toBeDisabled()
  await user.upload(screen.getByLabelText('Видео или звук с голосом'), movie('talk.mp4'))
  await user.click(screen.getByLabelText('Титры из звука'))
  await user.click(submit)
  await findOpenedJob('job1')

  const body = sentBody(fetchMock)
  expect((body.get('image') as File).name).toBe('city.mp4')
  expect((body.get('sound') as File).name).toBe('talk.mp4')
  expect(body.get('background_start')).toBe('2')
  expect(body.get('background_end')).toBe('5')
  expect(body.get('captions')).toBe('true')
  expect(body.has('text')).toBe(false)
})

test('cuts nothing from a picture', async () => {
  const user = userEvent.setup()
  const fetchMock = stubFetch(jsonResponse(voiceover(), 202))
  renderPage(<VoiceoverMaker />, '/voiceover')

  await user.upload(screen.getByLabelText('Фон для ролика'), picture())
  expect(screen.queryByLabelText('Начало')).not.toBeInTheDocument()
  await user.upload(screen.getByLabelText('Видео или звук с голосом'), movie('talk.mp4'))
  await user.click(screen.getByRole('button', { name: 'Сделать видео' }))
  await findOpenedJob('job1')

  const body = sentBody(fetchMock)
  expect(body.has('background_start')).toBe(false)
  expect(body.has('background_end')).toBe(false)
  expect(body.get('captions')).toBe('false')
})

test('voices the text over the picture and shows the video', async () => {
  const user = userEvent.setup()
  const fetchMock = stubFetch(
    jsonResponse(voiceover(), 202),
    jsonResponse(voiceover({ status: 'done', progress: 1 })),
  )
  renderPage(<VoiceoverMaker />, '/voiceover')

  const submit = screen.getByRole('button', { name: 'Сделать видео' })
  await user.upload(screen.getByLabelText('Фон для ролика'), picture())
  await readText(user)
  expect(screen.queryByLabelText('Видео или звук с голосом')).not.toBeInTheDocument()
  expect(submit).toBeDisabled()
  await user.type(screen.getByLabelText('Текст'), 'Stay positive.')
  await user.selectOptions(screen.getByLabelText('Голос'), 'chatterbox-male')
  expect(screen.getByLabelText('Образец голоса')).toHaveAttribute(
    'src',
    '/api/voices/chatterbox-male/sample',
  )
  await user.click(submit)

  expect(await findOpenedJob('job1')).toBeInTheDocument()

  const [url, init] = fetchMock.mock.calls[0] ?? []
  expect(url).toBe('/api/voiceovers')
  const body = init?.body as FormData
  expect(body.get('text')).toBe('Stay positive.')
  expect(body.get('voice')).toBe('chatterbox-male')
  expect((body.get('image') as File).name).toBe('quote.jpg')
  expect(body.has('sound')).toBe(false)
})

test('offers four voices, starts with fast Kokoro and needs real text', async () => {
  const user = userEvent.setup()
  renderPage(<VoiceoverMaker />, '/voiceover')

  await readText(user)
  expect(screen.getByLabelText('Голос')).toHaveValue('kokoro-female')
  expect(
    within(screen.getByLabelText('Голос'))
      .getAllByRole('option')
      .map((option) => option.textContent),
  ).toEqual([
    'Kokoro, женский (быстрый)',
    'Kokoro, мужской (быстрый)',
    'Chatterbox, женский',
    'Chatterbox, мужской',
  ])
  await user.upload(screen.getByLabelText('Фон для ролика'), picture())
  await user.type(screen.getByLabelText('Текст'), '   ')
  expect(screen.getByRole('button', { name: 'Сделать видео' })).toBeDisabled()
})

test('adds background music with chosen volume', async () => {
  const user = userEvent.setup()
  const fetchMock = stubFetch(
    jsonResponse(voiceover(), 202),
    jsonResponse(voiceover({ status: 'done', progress: 1 })),
  )
  renderPage(<VoiceoverMaker />, '/voiceover')

  await user.upload(screen.getByLabelText('Фон для ролика'), picture())
  await readText(user)
  await user.type(screen.getByLabelText('Текст'), 'Stay positive.')
  expect(screen.queryByLabelText('Громкость музыки')).not.toBeInTheDocument()
  await user.upload(
    screen.getByLabelText('Фоновая музыка'),
    new File(['mp3'], 'calm.mp3', { type: 'audio/mpeg' }),
  )
  fireEvent.change(screen.getByLabelText('Громкость музыки'), { target: { value: '37' } })
  expect(screen.getByText('Громкость музыки: 37%')).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Сделать видео' }))
  await findOpenedJob('job1')

  const body = sentBody(fetchMock)
  expect((body.get('music') as File).name).toBe('calm.mp3')
  expect(body.get('music_volume')).toBe('0.37')
})

test('sends no music when none is chosen', async () => {
  const user = userEvent.setup()
  const fetchMock = stubFetch(jsonResponse(voiceover(), 202))
  renderPage(<VoiceoverMaker />, '/voiceover')

  await user.upload(screen.getByLabelText('Фон для ролика'), picture())
  await readText(user)
  await user.type(screen.getByLabelText('Текст'), 'Hi')
  await user.click(screen.getByRole('button', { name: 'Сделать видео' }))

  const body = sentBody(fetchMock)
  expect(body.has('music')).toBe(false)
  expect(body.has('music_volume')).toBe(false)
})
