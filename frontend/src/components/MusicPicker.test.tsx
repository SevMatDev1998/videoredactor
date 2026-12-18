import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, expect, test, vi } from 'vitest'
import { jsonResponse, makeJob, stubFetch } from '../test/fakes'
import { useMusic } from '../hooks/useMusic'
import { createVoiceover } from '../api/client'
import { MusicPicker } from './MusicPicker'

beforeEach(() => {
  URL.createObjectURL = vi.fn(() => 'blob:music')
  URL.revokeObjectURL = vi.fn()
})

const picture = new File(['img'], 'quote.jpg', { type: 'image/jpeg' })
const mp3 = () => new File(['mp3'], 'calm.mp3', { type: 'audio/mpeg' })

function Page() {
  const music = useMusic()
  return (
    <>
      <MusicPicker music={music} disabled={false} pollIntervalMs={5} />
      <button
        disabled={!music.ready}
        onClick={() =>
          void createVoiceover(picture, { text: 'Hi', voice: 'kokoro-male' }, false, music.choice)
        }
      >
        Отправить
      </button>
    </>
  )
}

const send = () => screen.getByRole('button', { name: 'Отправить' })
const piece = () => within(screen.getByRole('group', { name: 'Кусок музыки' }))

test('takes a piece of the music from a link', async () => {
  const user = userEvent.setup()
  const download = makeJob({ id: 'yt1', kind: 'download', download_mode: 'audio', title: 'Song' })
  const fetchMock = stubFetch(
    jsonResponse(download, 202),
    jsonResponse({ ...download, status: 'processing' }),
    jsonResponse({ ...download, status: 'done', progress: 1 }),
    new Response('sound'),
    jsonResponse(makeJob(), 202),
  )
  render(<Page />)
  expect(send()).toBeEnabled()

  await user.type(screen.getByLabelText('Ссылка на музыку'), 'https://youtu.be/jNQXAC9IVRw')
  await user.click(screen.getByRole('button', { name: 'Загрузить музыку' }))
  expect(send()).toBeDisabled()

  const player = (await screen.findByLabelText('Прослушать музыку')) as HTMLAudioElement
  expect(player).toHaveAttribute('src', 'blob:music')
  expect(screen.getByText('Song.m4a')).toBeInTheDocument()
  Object.defineProperty(player, 'currentTime', { value: 75, configurable: true })
  await user.click(piece().getByRole('button', { name: 'Начало отсюда' }))
  await user.type(piece().getByLabelText('Конец'), '1:45')
  expect(send()).toBeEnabled()
  await user.click(send())

  const request = fetchMock.mock.calls[0]?.[1]?.body as FormData
  expect(request.get('mode')).toBe('audio')
  const [, sent] = fetchMock.mock.calls.at(-1) ?? []
  const body = sent?.body as FormData
  expect((body.get('music') as File).name).toBe('Song.m4a')
  expect(body.get('music_start')).toBe('75')
  expect(body.get('music_end')).toBe('105')
})

test('sends the whole track when no piece is chosen', async () => {
  const user = userEvent.setup()
  const fetchMock = stubFetch(jsonResponse(makeJob(), 202))
  render(<Page />)

  await user.upload(screen.getByLabelText('Фоновая музыка'), mp3())
  await user.click(send())

  const body = fetchMock.mock.calls[0]?.[1]?.body as FormData
  expect((body.get('music') as File).name).toBe('calm.mp3')
  expect(body.has('music_start')).toBe(false)
  expect(body.has('music_end')).toBe(false)
})

test('waits for a correct piece and can drop the music', async () => {
  const user = userEvent.setup()
  render(<Page />)
  await user.upload(screen.getByLabelText('Фоновая музыка'), mp3())

  await user.type(piece().getByLabelText('Начало'), '2:00')
  await user.type(piece().getByLabelText('Конец'), '1:00')
  expect(send()).toBeDisabled()

  await user.click(screen.getByRole('button', { name: 'Убрать музыку' }))
  expect(screen.queryByRole('group', { name: 'Кусок музыки' })).not.toBeInTheDocument()
  expect(send()).toBeEnabled()
})

test('a failed download does not block the video', async () => {
  const user = userEvent.setup()
  stubFetch(jsonResponse({ detail: 'Нужна ссылка на YouTube или Instagram' }, 422))
  render(<Page />)

  await user.type(screen.getByLabelText('Ссылка на музыку'), 'https://vimeo.com/1')
  await user.click(screen.getByRole('button', { name: 'Загрузить музыку' }))

  expect(await screen.findByRole('alert')).toHaveTextContent('Нужна ссылка')
  expect(send()).toBeEnabled()
})
