import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, test, vi } from 'vitest'
import { jsonResponse, makeJob, stubFetch } from '../test/fakes'
import { JobResult } from './JobResult'

test('follows the job and shows the finished video', async () => {
  stubFetch(
    jsonResponse(makeJob({ kind: 'edit', status: 'processing', progress: 0.4 })),
    jsonResponse(makeJob({ kind: 'edit', status: 'done', progress: 1 })),
  )
  render(<JobResult jobId="job1" pollIntervalMs={5} onBack={vi.fn()} />)

  const link = await screen.findByRole('link', { name: 'Скачать ролик' })
  expect(link).toHaveAttribute('href', '/api/jobs/job1/video')
  expect(screen.getByLabelText('Готовый ролик')).toHaveAttribute('src', '/api/jobs/job1/video')
})

test('shows the text of a finished recognition', async () => {
  stubFetch(
    jsonResponse(
      makeJob({ status: 'done', progress: 1, segments: [{ start: 1, end: 2, text: 'Բարեւ' }] }),
    ),
  )
  render(<JobResult jobId="job1" pollIntervalMs={5} onBack={vi.fn()} />)

  expect(await screen.findByText('Բարեւ')).toBeInTheDocument()
  expect(screen.queryByLabelText('Готовый ролик')).not.toBeInTheDocument()
})

test('shows why the job failed and leads back to the form', async () => {
  const user = userEvent.setup()
  stubFetch(jsonResponse(makeJob({ kind: 'reel', status: 'failed', error: 'Не удалось' })))
  const onBack = vi.fn()
  render(<JobResult jobId="job1" pollIntervalMs={5} onBack={onBack} />)

  expect(await screen.findByRole('alert')).toHaveTextContent('Не удалось')
  await user.click(screen.getByRole('button', { name: 'Сделать еще' }))
  expect(onBack).toHaveBeenCalledOnce()
})

test('says when the result is gone', async () => {
  stubFetch(jsonResponse({ detail: 'Задача не найдена' }, 404))
  render(<JobResult jobId="gone" pollIntervalMs={5} onBack={vi.fn()} />)

  expect(await screen.findByRole('alert')).toHaveTextContent(
    'Результат не найден. Возможно, он уже удален.',
  )
  expect(screen.getByRole('button', { name: 'Сделать еще' })).toBeInTheDocument()
})

test('offers to change the reel or start a new one', async () => {
  const user = userEvent.setup()
  stubFetch(jsonResponse(makeJob({ kind: 'edit', status: 'done', progress: 1 })))
  const onBack = vi.fn()
  render(<JobResult jobId="job1" pollIntervalMs={5} onBack={onBack} onNew={vi.fn()} />)

  await user.click(await screen.findByRole('button', { name: 'Изменить' }))
  expect(onBack).toHaveBeenCalledOnce()
  expect(screen.getByRole('button', { name: 'Новый ролик' })).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Сделать еще' })).not.toBeInTheDocument()
})
