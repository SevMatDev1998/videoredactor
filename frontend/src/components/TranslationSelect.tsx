import type { TargetLanguage } from '../api/client'
import { TRANSLATIONS } from '../languages'
import { useTranslation } from 'react-i18next'

interface Props {
  label: string
  noneLabel: string
  value: TargetLanguage | null
  disabled: boolean
  onChange: (language: TargetLanguage | null) => void
}

export function TranslationSelect({ label, noneLabel, value, disabled, onChange }: Props) {
  const { t } = useTranslation()
  return (
    <label className="field">
      <span>{label}</span>
      <select
        aria-label={label}
        value={value ?? ''}
        disabled={disabled}
        onChange={(event) => onChange((event.target.value || null) as TargetLanguage | null)}
      >
        <option value="">{noneLabel}</option>
        {TRANSLATIONS.map((lang) => (
          <option key={lang} value={lang}>
            {t(`languages.${lang}`)}
          </option>
        ))}
      </select>
    </label>
  )
}
