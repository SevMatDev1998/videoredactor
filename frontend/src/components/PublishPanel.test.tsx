import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, test, vi } from 'vitest'
import { jsonResponse, makeJob } from '../test/fakes'
import { PublishPanel } from './PublishPanel'

const ACCOUNT = { id: '17', username: 'lume' }
const PUBLISHING = makeJob({ id: 'pub1', kind: 'publish', status: 'processing', progress: 0.3 })

function stubInstagram(account: Response, ...progress: Response[]) {
  const sent: FormData[] = []
  vi.stubGlobal('fetch', async (url: string, init?: RequestInit) => {
    if (url === '/api/instagram') return account.clone()
    if (url === '/api/jobs/job1/publish') {
      sent.push(init?.body as FormData)
      return jsonResponse(PUBLISHING, 202)
    }
    const next = progress.length > 1 ? progress.shift() : progress[0]
    return next!.clone()
  })
  return sent
}

const show = () =>
  render(<PublishPanel job={makeJob({ kind: 'edit', status: 'done' })} pollIntervalMs={5} />)

test('publishes a reel with a caption and links to it', async () => {
  const user = userEvent.setup()
  const sent = stubInstagram(
    jsonResponse(ACCOUNT),
    jsonResponse(PUBLISHING),
    jsonResponse({
      ...PUBLISHING,
      status: 'done',
      progress: 1,
      post_url: 'https://www.instagram.com/reel/abc/',
    }),
  )
  show()

  await user.type(await screen.findByLabelText('Подпись'), 'Hello #lume')
  await user.click(screen.getByRole('button', { name: 'Опубликовать в @lume' }))

  expect(await screen.findByRole('link', { name: 'Открыть в Instagram' })).toHaveAttribute(
    'href',
    'https://www.instagram.com/reel/abc/',
  )
  expect(screen.queryByRole('button', { name: 'Опубликовать в @lume' })).not.toBeInTheDocument()
  expect(sent[0]?.get('target')).toBe('reels')
  expect(sent[0]?.get('caption')).toBe('Hello #lume')
})

test('stories have no caption', async () => {
  const user = userEvent.setup()
  const sent = stubInstagram(jsonResponse(ACCOUNT), jsonResponse(PUBLISHING))
  show()

  await user.type(await screen.findByLabelText('Подпись'), 'Hello')
  await user.selectOptions(screen.getByLabelText('Куда опубликовать'), 'stories')
  expect(screen.queryByLabelText('Подпись')).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Опубликовать в @lume' }))

  expect(await screen.findByText('Публикация в Instagram')).toBeInTheDocument()
  expect(sent[0]?.get('target')).toBe('stories')
  expect(sent[0]?.has('caption')).toBe(false)
})

test('shows why publishing failed and lets try again', async () => {
  const user = userEvent.setup()
  stubInstagram(
    jsonResponse(ACCOUNT),
    jsonResponse({ ...PUBLISHING, status: 'failed', error: 'Instagram не принял ролик' }),
  )
  show()

  await user.click(await screen.findByRole('button', { name: 'Опубликовать в @lume' }))

  expect(await screen.findByRole('alert')).toHaveTextContent('Instagram не принял ролик')
  expect(screen.getByRole('button', { name: 'Опубликовать в @lume' })).toBeEnabled()
})

test('says when the connection to instagram is broken', async () => {
  stubInstagram(jsonResponse({ detail: 'Токен устарел' }, 502))
  show()
  expect(await screen.findByRole('alert')).toHaveTextContent('Токен устарел')
  expect(screen.queryByRole('button')).not.toBeInTheDocument()
})

test('is hidden while instagram is not set up', async () => {
  stubInstagram(jsonResponse(null))
  const { container } = show()
  await new Promise((resolve) => setTimeout(resolve, 20))
  expect(container).toBeEmptyDOMElement()
})
