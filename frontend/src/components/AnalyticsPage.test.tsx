import { render, screen, within } from '@testing-library/react'
import { expect, test } from 'vitest'
import { jsonResponse, stubFetch } from '../test/fakes'
import { AnalyticsPage } from './AnalyticsPage'

const STATS = {
  site: 'maxuplife.com',
  time_zone: 'America/Los_Angeles',
  online: 2,
  today: { users: 4, sessions: 5, views: 9 },
  week: { users: 32, sessions: 60, views: 256 },
  previous_week: { users: 30, sessions: 46, views: 278 },
  days: [
    { name: '2026-12-15', total: 0 },
    { name: '2026-12-16', total: 10 },
  ],
  pages: [{ name: '/login', total: 27 }],
  sources: [{ name: '(direct)', total: 23 }],
  countries: [],
}

test('shows the numbers of the site', async () => {
  stubFetch(jsonResponse(STATS))
  render(<AnalyticsPage />)

  expect(await screen.findByText('maxuplife.com')).toBeInTheDocument()
  const users = screen.getByText('Посетители за 7 дней').parentElement as HTMLElement
  expect(within(users).getByText('32')).toBeInTheDocument()
  expect(within(users).getByText('Неделей раньше: 30')).toBeInTheDocument()
  expect(screen.getByText('/login').parentElement).toHaveTextContent('27')
  expect(screen.getByText('Напрямую').parentElement).toHaveTextContent('23')
  expect(screen.getByText(/16 дек/).parentElement).toHaveTextContent('10')
  expect(screen.getByText('Пока нет данных')).toBeInTheDocument()
})

test('says when the key is not set', async () => {
  stubFetch(jsonResponse(null))
  render(<AnalyticsPage />)
  expect(await screen.findByText(/Google Analytics не подключен/)).toBeInTheDocument()
})

test('shows why the numbers did not load', async () => {
  stubFetch(jsonResponse({ detail: 'Нет доступа' }, 502))
  render(<AnalyticsPage />)
  expect(await screen.findByRole('alert')).toHaveTextContent('Нет доступа')
})
