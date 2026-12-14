import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, expect, test, vi } from 'vitest'
import { extractAudio } from '../audio/extractAudio'
import { loadFromYoutube, stubFetch, youtubeResponses } from '../test/fakes'
import { VideoToAudio } from './VideoToAudio'

vi.mock('../audio/extractAudio', () => ({ extractAudio: vi.fn() }))

const video = () => new File(['data'], 'IMG_1769.MOV', { type: 'video/quicktime' })
const audio = new File(['sound'], 'IMG_1769.m4a', { type: 'audio/mp4' })

beforeEach(() => {
  vi.mocked(extractAudio).mockReset()
  URL.createObjectURL = vi.fn(() => 'blob:audio')
  URL.revokeObjectURL = vi.fn()
})

test('extracts audio and offers it for download and recognition', async () => {
  const user = userEvent.setup()
  vi.mocked(extractAudio).mockImplementation(async (_file, onProgress) => {
    onProgress(1)
    return audio
  })
  const onUseAudio = vi.fn()
  render(<VideoToAudio onUseAudio={onUseAudio} />)

  expect(screen.getByRole('button', { name: 'Извлечь звук' })).toBeDisabled()
  await user.upload(screen.getByLabelText('Видео для извлечения звука'), video())
  await user.click(screen.getByRole('button', { name: 'Извлечь звук' }))

  const link = await screen.findByRole('link', { name: 'Скачать IMG_1769.m4a' })
  expect(link).toHaveAttribute('href', 'blob:audio')
  expect(link).toHaveAttribute('download', 'IMG_1769.m4a')

  await user.click(screen.getByRole('button', { name: 'Распознать этот файл' }))
  expect(onUseAudio).toHaveBeenCalledWith(audio)
})

test('shows the extraction error', async () => {
  const user = userEvent.setup()
  vi.mocked(extractAudio).mockRejectedValue(new Error('В этом видео нет звуковой дорожки'))
  render(<VideoToAudio onUseAudio={vi.fn()} />)

  await user.upload(screen.getByLabelText('Видео для извлечения звука'), video())
  await user.click(screen.getByRole('button', { name: 'Извлечь звук' }))

  expect(await screen.findByRole('alert')).toHaveTextContent('В этом видео нет звуковой дорожки')
})

test('extracts only the chosen piece', async () => {
  const user = userEvent.setup()
  vi.mocked(extractAudio).mockResolvedValue(audio)
  render(<VideoToAudio onUseAudio={vi.fn()} />)

  await user.upload(screen.getByLabelText('Видео для извлечения звука'), video())
  expect(screen.getByLabelText('Исходное видео')).toBeInTheDocument()
  await user.type(screen.getByLabelText('Начало'), '0:05')
  await user.type(screen.getByLabelText('Конец'), '0:20')
  expect(screen.getByText('Длина отрывка: 15 с')).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Извлечь звук' }))

  expect(extractAudio).toHaveBeenCalledWith(expect.any(File), expect.any(Function), {
    start: 5,
    end: 20,
  })
})

test('extracts the whole sound when no time is given', async () => {
  const user = userEvent.setup()
  vi.mocked(extractAudio).mockResolvedValue(audio)
  render(<VideoToAudio onUseAudio={vi.fn()} />)

  await user.upload(screen.getByLabelText('Видео для извлечения звука'), video())
  await user.click(screen.getByRole('button', { name: 'Извлечь звук' }))

  expect(extractAudio).toHaveBeenCalledWith(expect.any(File), expect.any(Function), {})
})

test('blocks extraction when the time is written wrong', async () => {
  const user = userEvent.setup()
  render(<VideoToAudio onUseAudio={vi.fn()} />)

  await user.upload(screen.getByLabelText('Видео для извлечения звука'), video())
  await user.type(screen.getByLabelText('Начало'), 'abc')

  expect(screen.getByText('Время пиши как 75, 1:15 или 1:01:15')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Извлечь звук' })).toBeDisabled()
})

test('takes the video from a YouTube link', async () => {
  const user = userEvent.setup()
  vi.mocked(extractAudio).mockResolvedValue(audio)
  stubFetch(...youtubeResponses('Me at the zoo'))
  render(<VideoToAudio onUseAudio={vi.fn()} />)

  await loadFromYoutube(user)
  expect(await screen.findByText('Me at the zoo.mp4')).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Извлечь звук' }))

  expect(vi.mocked(extractAudio).mock.calls[0]?.[0].name).toBe('Me at the zoo.mp4')
})
