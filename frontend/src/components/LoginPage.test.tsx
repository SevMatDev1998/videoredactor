import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, test, vi } from 'vitest'
import { jsonResponse, stubFetch } from '../test/fakes'
import { LoginPage } from './LoginPage'

test('lets in with the right login and password', async () => {
  const user = userEvent.setup()
  const fetchMock = stubFetch(new Response(null, { status: 204 }))
  const onLogin = vi.fn()
  render(<LoginPage onLogin={onLogin} />)

  await user.type(screen.getByLabelText('Логин'), 'admin')
  await user.type(screen.getByLabelText('Пароль'), 's3cret')
  await user.click(screen.getByRole('button', { name: 'Войти' }))

  expect(onLogin).toHaveBeenCalledOnce()
  const [url, init] = fetchMock.mock.calls[0] ?? []
  expect(url).toBe('/api/login')
  const body = init?.body as FormData
  expect(body.get('login')).toBe('admin')
  expect(body.get('password')).toBe('s3cret')
})

test('says when the pair is wrong', async () => {
  const user = userEvent.setup()
  stubFetch(jsonResponse({ detail: 'Неверный логин или пароль' }, 401))
  const onLogin = vi.fn()
  render(<LoginPage onLogin={onLogin} />)

  await user.type(screen.getByLabelText('Логин'), 'admin')
  await user.type(screen.getByLabelText('Пароль'), 'nope{Enter}')

  expect(await screen.findByRole('alert')).toHaveTextContent('Неверный логин или пароль')
  expect(onLogin).not.toHaveBeenCalled()
})

test('keeps the button off until both fields are filled', async () => {
  const user = userEvent.setup()
  render(<LoginPage onLogin={vi.fn()} />)

  const submit = screen.getByRole('button', { name: 'Войти' })
  expect(submit).toBeDisabled()
  await user.type(screen.getByLabelText('Логин'), 'admin')
  expect(submit).toBeDisabled()
  await user.type(screen.getByLabelText('Пароль'), 'x')
  expect(submit).toBeEnabled()
})
