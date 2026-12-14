import { useTranslation } from 'react-i18next'
import { setUiLanguage, type UiLanguage } from '../i18n'

const NAMES: Record<UiLanguage, string> = { ru: 'Русский', en: 'English' }

export function UiLanguageSwitch() {
  const { t, i18n } = useTranslation()
  return (
    <select
      className="app__language"
      aria-label={t('app.uiLanguage')}
      value={i18n.language}
      onChange={(event) => setUiLanguage(event.target.value as UiLanguage)}
    >
      {Object.entries(NAMES).map(([code, name]) => (
        <option key={code} value={code}>
          {name}
        </option>
      ))}
    </select>
  )
}
