import { useState, type FormEvent } from 'react'
import { logIn } from '../api/client'
import { useTranslation } from 'react-i18next'

interface Props {
  onLogin: () => void
}

export function LoginPage({ onLogin }: Props) {
  const { t } = useTranslation()
  const [login, setLogin] = useState('')
  const [password, setPassword] = useState('')
  const [sending, setSending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const ready = login.trim() !== '' && password !== ''

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!ready) return
    setSending(true)
    setError(null)
    try {
      await logIn(login.trim(), password)
      onLogin()
    } catch (err) {
      setError(err instanceof Error ? err.message : t('login.failed'))
      setSending(false)
    }
  }

  return (
    <form className="upload login" onSubmit={submit}>
      <h2>{t('login.title')}</h2>
      <label className="field">
        <span>{t('login.login')}</span>
        <input
          aria-label={t('login.login')}
          autoComplete="username"
          value={login}
          disabled={sending}
          onChange={(event) => setLogin(event.target.value)}
        />
      </label>
      <label className="field">
        <span>{t('login.password')}</span>
        <input
          aria-label={t('login.password')}
          type="password"
          autoComplete="current-password"
          value={password}
          disabled={sending}
          onChange={(event) => setPassword(event.target.value)}
        />
      </label>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <button type="submit" className="button" disabled={!ready || sending}>
        {t('login.submit')}
      </button>
    </form>
  )
}
