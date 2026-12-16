import { useTranslation } from 'react-i18next'
import type { Page } from '../pages'

export function PageIntro({ page }: { page: Page }) {
  const { t } = useTranslation()
  const steps = t(`pages.${page.id}.steps`, { returnObjects: true })
  return (
    <header className="page-intro">
      <h2>{t(`pages.${page.id}.title`)}</h2>
      <details className="page-intro__help">
        <summary>
          <h3>{t('app.howTo')}</h3>
        </summary>
        <p className="page-intro__summary">{t(`pages.${page.id}.summary`)}</p>
        <ol className="page-intro__steps">
          {steps.map((step) => (
            <li key={step}>{step}</li>
          ))}
        </ol>
      </details>
    </header>
  )
}
