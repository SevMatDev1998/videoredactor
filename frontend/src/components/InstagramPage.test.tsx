import { render, screen } from '@testing-library/react'
import { expect, test, vi } from 'vitest'
import { jsonResponse } from '../test/fakes'
import { InstagramPage } from './InstagramPage'

function stubInstagram(posts: Response) {
  vi.stubGlobal('fetch', async (url: string) =>
    url === '/api/instagram' ? jsonResponse({ id: '17', username: 'lume' }) : posts.clone(),
  )
}

test('shows the account and links to the published posts', async () => {
  stubInstagram(
    jsonResponse([
      {
        id: 'm1',
        permalink: 'https://www.instagram.com/reel/abc/',
        timestamp: '2026-12-15T12:00:00+0000',
        caption: 'Stay calm',
        image_url: 'https://cdn.example/cover.jpg',
      },
    ]),
  )
  render(<InstagramPage />)

  expect(await screen.findByText('Подключен аккаунт @lume')).toBeInTheDocument()
  const link = screen.getByRole('link', { name: /Stay calm/ })
  expect(link).toHaveAttribute('href', 'https://www.instagram.com/reel/abc/')
  expect(link).toHaveTextContent('15 декабря')
})

test('says when there are no posts', async () => {
  stubInstagram(jsonResponse([]))
  render(<InstagramPage />)
  expect(await screen.findByText('Пока нет публикаций.')).toBeInTheDocument()
})

test('shows why the posts did not load', async () => {
  stubInstagram(jsonResponse({ detail: 'Нет связи с Instagram' }, 502))
  render(<InstagramPage />)
  expect(await screen.findByRole('alert')).toHaveTextContent('Нет связи с Instagram')
})
