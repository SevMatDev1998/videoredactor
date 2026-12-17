import { render, screen } from '@testing-library/react'
import { expect, test, vi } from 'vitest'
import { jsonResponse } from '../test/fakes'
import { InstagramPage } from './InstagramPage'

function stubInstagram(posts: Response) {
  vi.stubGlobal('fetch', async (url: string) =>
    url === '/api/instagram'
      ? jsonResponse({ id: '17', username: 'lume', followers_count: 26 })
      : posts.clone(),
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
        likes: 9,
        comments: 0,
      },
      {
        id: 'm2',
        permalink: 'https://www.instagram.com/reel/def/',
        timestamp: '2026-12-16T12:00:00+0000',
        caption: 'Hidden likes',
        image_url: null,
        likes: null,
        comments: 3,
      },
    ]),
  )
  render(<InstagramPage />)

  expect(await screen.findByText('Подключен аккаунт @lume')).toBeInTheDocument()
  const link = screen.getByRole('link', { name: /Stay calm/ })
  expect(link).toHaveAttribute('href', 'https://www.instagram.com/reel/abc/')
  expect(link).toHaveTextContent('15 декабря')
  expect(link).toHaveTextContent('Лайки: 9')
  expect(link).toHaveTextContent('Комментарии: 0')
  const hidden = screen.getByRole('link', { name: /Hidden likes/ })
  expect(hidden).not.toHaveTextContent('Лайки')
  expect(hidden).toHaveTextContent('Комментарии: 3')
  expect(screen.getByText('Подписчики: 26')).toBeInTheDocument()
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
