import type { CleanMode } from '../api/client'
import { useTranslation } from 'react-i18next'

const MODES: CleanMode[] = ['best', 'quality', 'fast']

interface Props {
  value: CleanMode
  disabled: boolean
  onChange: (mode: CleanMode) => void
}

export function CleanModeSelect({ value, disabled, onChange }: Props) {
  const { t } = useTranslation()
  return (
    <label className="field">
      <span>{t('cleanup.mode')}</span>
      <select
        aria-label={t('cleanup.mode')}
        value={value}
        disabled={disabled}
        onChange={(event) => onChange(event.target.value as CleanMode)}
      >
        {MODES.map((mode) => (
          <option key={mode} value={mode}>
            {t(`cleanup.${mode}`)}
          </option>
        ))}
      </select>
    </label>
  )
}
