import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, test, vi } from 'vitest'
import type { Job } from '../api/client'
import { jsonResponse, makeJob } from '../test/fakes'
import { NewReel } from './NewReel'

function stubEditor(current: Job | null, erased = new Response(null, { status: 204 })) {
  const fetchMock = vi.fn(async (url: string) =>
    url === '/api/editor' ? jsonResponse(current) : erased.clone(),
  )
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

const finished = makeJob({ id: 'edit1', kind: 'edit', status: 'done' })

test('warns before erasing the current reel and offers to download it', async () => {
  const user = userEvent.setup()
  const fetchMock = stubEditor(finished)
  const onNew = vi.fn()
  render(<NewReel onNew={onNew} />)

  await user.click(screen.getByRole('button', { name: 'Новый ролик' }))
  expect(await screen.findByText(/будут удалены/)).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Скачать ролик' })).toHaveAttribute(
    'href',
    '/api/jobs/edit1/video',
  )
  expect(onNew).not.toHaveBeenCalled()

  await user.click(screen.getByRole('button', { name: 'Удалить и начать новый' }))
  expect(onNew).toHaveBeenCalledOnce()
  expect(fetchMock.mock.calls.map(([url]) => url)).toEqual(['/api/editor', '/api/editor/new'])
})

test('cancelling keeps the reel', async () => {
  const user = userEvent.setup()
  const fetchMock = stubEditor(finished)
  render(<NewReel onNew={vi.fn()} />)
  await user.click(screen.getByRole('button', { name: 'Новый ролик' }))
  await user.click(await screen.findByRole('button', { name: 'Отмена' }))

  expect(screen.getByRole('button', { name: 'Новый ролик' })).toBeInTheDocument()
  expect(fetchMock).toHaveBeenCalledOnce()
})

test('starts right away when there is nothing to lose', async () => {
  const user = userEvent.setup()
  stubEditor(null)
  const onNew = vi.fn()
  render(<NewReel onNew={onNew} />)
  await user.click(screen.getByRole('button', { name: 'Новый ролик' }))
  await vi.waitFor(() => expect(onNew).toHaveBeenCalledOnce())
})

test('explains why the reel cannot be erased yet', async () => {
  const user = userEvent.setup()
  stubEditor(finished, jsonResponse({ detail: 'Ролик публикуется, подожди немного' }, 409))
  const onNew = vi.fn()
  render(<NewReel onNew={onNew} />)
  await user.click(screen.getByRole('button', { name: 'Новый ролик' }))
  await user.click(await screen.findByRole('button', { name: 'Удалить и начать новый' }))

  expect(await screen.findByRole('alert')).toHaveTextContent('Ролик публикуется')
  expect(onNew).not.toHaveBeenCalled()
})
