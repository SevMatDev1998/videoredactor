import type { TextReader } from '../api/client'
import { useTranslation } from 'react-i18next'

interface Props {
  readers: TextReader[]
  value: TextReader | undefined
  disabled: boolean
  onChange: (reader: TextReader) => void
}

export function TextReaderSelect({ readers, value, disabled, onChange }: Props) {
  const { t } = useTranslation()
  if (readers.length < 2) return null
  return (
    <label className="field">
      <span>{t('cleanup.reader')}</span>
      <select
        aria-label={t('cleanup.reader')}
        value={value}
        disabled={disabled}
        onChange={(event) => onChange(event.target.value as TextReader)}
      >
        {readers.map((reader) => (
          <option key={reader} value={reader}>
            {t(`cleanup.${reader}`)}
          </option>
        ))}
      </select>
    </label>
  )
}
