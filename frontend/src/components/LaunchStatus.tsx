import type { Launch } from '../hooks/useLaunch'
import { useTranslation } from 'react-i18next'

export function LaunchStatus({ launch: { uploading, error } }: { launch: Launch }) {
  const { t } = useTranslation()
  return (
    <>
      {uploading && <p className="status">{t('common.uploadingFiles')}</p>}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </>
  )
}
