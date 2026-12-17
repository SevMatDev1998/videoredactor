import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  getInstagramAccount,
  getInstagramPosts,
  type InstagramAccount,
  type InstagramPost,
} from '../api/client'

interface Profile {
  account: InstagramAccount | null
  posts: InstagramPost[]
}

async function loadProfile(): Promise<Profile> {
  const account = await getInstagramAccount()
  return { account, posts: account ? await getInstagramPosts() : [] }
}

export function InstagramPage() {
  const { t, i18n } = useTranslation()
  const [profile, setProfile] = useState<Profile | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    loadProfile().then(
      (loaded) => {
        if (!cancelled) setProfile(loaded)
      },
      (err: Error) => {
        if (!cancelled) setError(err.message)
      },
    )
    return () => {
      cancelled = true
    }
  }, [])

  if (error) {
    return (
      <p className="error" role="alert">
        {error}
      </p>
    )
  }
  if (!profile) return <p className="status">{t('instagram.loading')}</p>
  if (!profile.account) return <p className="status">{t('instagram.missing')}</p>

  return (
    <>
      <p className="status">{t('instagram.connected', { username: profile.account.username })}</p>
      {typeof profile.account.followers_count === 'number' && (
        <p className="status">
          {t('instagram.followers', { total: profile.account.followers_count })}
        </p>
      )}
      {profile.posts.length === 0 && <p className="status">{t('instagram.empty')}</p>}
      <ul className="posts">
        {profile.posts.map((post) => (
          <li key={post.id}>
            <a className="posts__link" href={post.permalink} target="_blank" rel="noreferrer">
              {post.image_url ? (
                <img
                  className="posts__cover"
                  src={post.image_url}
                  alt=""
                  loading="lazy"
                  referrerPolicy="no-referrer"
                />
              ) : (
                <span className="posts__cover" />
              )}
              <span className="posts__caption">{post.caption || t('instagram.noCaption')}</span>
              <time className="status" dateTime={post.timestamp}>
                {new Date(post.timestamp).toLocaleDateString(i18n.language, {
                  day: 'numeric',
                  month: 'long',
                })}
              </time>
              {typeof post.likes === 'number' && (
                <span className="status">{t('instagram.likes', { total: post.likes })}</span>
              )}
              {typeof post.comments === 'number' && (
                <span className="status">{t('instagram.comments', { total: post.comments })}</span>
              )}
            </a>
          </li>
        ))}
      </ul>
    </>
  )
}
