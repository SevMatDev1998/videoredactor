import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { ANALYTICS, EDITOR, INSTAGRAM, TOOLS, type Page } from '../pages'
import { Icon, type IconName } from './Icon'
import { UiLanguageSwitch } from './UiLanguageSwitch'

interface Props {
  page: Page
  onLogOut: () => void
}

interface Section {
  name: 'create' | 'tools' | 'instagram' | 'analytics'
  icon: IconName
  pages: Page[]
}

const SECTIONS: Section[] = [
  { name: 'create', icon: 'plus', pages: [EDITOR] },
  { name: 'tools', icon: 'tools', pages: TOOLS },
  { name: 'instagram', icon: 'camera', pages: [INSTAGRAM] },
  { name: 'analytics', icon: 'chart', pages: [ANALYTICS] },
]

export function SideMenu({ page, onLogOut }: Props) {
  const { t } = useTranslation()
  return (
    <header className="side">
      <h1 className="side__brand">Videotranslator</h1>
      <nav className="side__nav" aria-label={t('app.sections')}>
        {SECTIONS.map(({ name, icon, pages }) => (
          <Link
            key={name}
            to={pages[0]?.path ?? EDITOR.path}
            className="side__link"
            aria-current={pages.includes(page) ? 'true' : undefined}
          >
            <Icon name={icon} />
            {t(`app.${name}`)}
          </Link>
        ))}
      </nav>
      <div className="side__actions">
        <UiLanguageSwitch />
        <button type="button" className="button button--ghost" onClick={onLogOut}>
          {t('app.logout')}
        </button>
      </div>
    </header>
  )
}
