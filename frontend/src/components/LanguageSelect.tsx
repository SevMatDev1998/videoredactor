import type { Language } from '../api/client'
import { LANGUAGES } from '../languages'
import { useTranslation } from 'react-i18next'

interface Props {
  value: Language
  disabled: boolean
  onChange: (language: Language) => void
}

export function LanguageSelect({ value, disabled, onChange }: Props) {
  const { t } = useTranslation()
  return (
    <label className="field">
      <span>{t('transcribe.language')}</span>
      <select
        aria-label={t('transcribe.language')}
        value={value}
        disabled={disabled}
        onChange={(event) => onChange(event.target.value as Language)}
      >
        {LANGUAGES.map((lang) => (
          <option key={lang} value={lang}>
            {t(`languages.${lang}`)}
          </option>
        ))}
      </select>
    </label>
  )
}
