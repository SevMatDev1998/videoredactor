import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { getSiteStats, type SiteStats } from '../api/client'

interface RankedProps {
  title: string
  rows: SiteStats['pages']
}

function Ranked({ title, rows }: RankedProps) {
  const { t } = useTranslation()
  return (
    <section className="stats__card">
      <h3>{title}</h3>
      {rows.length === 0 && <p className="status">{t('analytics.empty')}</p>}
      <ol className="stats__list">
        {rows.map(({ name, total }) => (
          <li key={name}>
            <span className="stats__name">
              {name === '(direct)' ? t('analytics.direct') : name}
            </span>
            <span>{total}</span>
          </li>
        ))}
      </ol>
    </section>
  )
}

export function AnalyticsPage() {
  const { t, i18n } = useTranslation()
  const [stats, setStats] = useState<SiteStats | null>()
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    getSiteStats().then(
      (loaded) => {
        if (!cancelled) setStats(loaded)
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
  if (stats === undefined) return <p className="status">{t('analytics.loading')}</p>
  if (stats === null) return <p className="status">{t('analytics.missing')}</p>

  const busiest = Math.max(1, ...stats.days.map((day) => day.total))
  const weekly = (['users', 'sessions', 'views'] as const).map((name) => ({
    name,
    total: stats.week[name],
    note: t('analytics.before', { total: stats.previous_week[name] }),
  }))
  const tiles = [
    { name: 'online' as const, total: stats.online, note: t('analytics.halfHour') },
    { name: 'today' as const, total: stats.today.users, note: t('analytics.todayNote') },
    ...weekly,
  ]

  return (
    <div className="stats">
      <h3 className="stats__site">{stats.site}</h3>
      <dl className="stats__tiles">
        {tiles.map(({ name, total, note }) => (
          <div key={name} className="stats__card">
            <dt>{t(`analytics.${name}`)}</dt>
            <dd className="stats__total">{total}</dd>
            <dd className="status">{note}</dd>
          </div>
        ))}
      </dl>
      <section className="stats__card">
        <h3>{t('analytics.byDay')}</h3>
        <ol className="stats__days">
          {stats.days.map(({ name, total }) => (
            <li key={name}>
              <span>{total}</span>
              <span
                className="stats__bar"
                style={{ height: `${(total / busiest) * 120}px` }}
                aria-hidden="true"
              />
              <time dateTime={name}>
                {new Date(`${name}T12:00:00`).toLocaleDateString(i18n.language, {
                  day: 'numeric',
                  month: 'short',
                })}
              </time>
            </li>
          ))}
        </ol>
      </section>
      <div className="stats__columns">
        <Ranked title={t('analytics.pages')} rows={stats.pages} />
        <Ranked title={t('analytics.sources')} rows={stats.sources} />
        <Ranked title={t('analytics.countries')} rows={stats.countries} />
      </div>
      <p className="status">{t('analytics.zone', { zone: stats.time_zone })}</p>
    </div>
  )
}
