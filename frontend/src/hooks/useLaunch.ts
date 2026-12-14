import { useState } from 'react'
import { useLocation, useNavigate } from 'react-router'
import type { Job } from '../api/client'
import i18n from '../i18n'

export function useLaunch() {
  const navigate = useNavigate()
  const { pathname } = useLocation()
  const [uploading, setUploading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const launch = async (create: () => Promise<Job>) => {
    setUploading(true)
    setError(null)
    try {
      const job = await create()
      void navigate(`${pathname}/${job.id}`)
    } catch (err) {
      setError(err instanceof Error ? err.message : i18n.t('errors.upload'))
    } finally {
      setUploading(false)
    }
  }

  return { uploading, error, launch }
}

export type Launch = ReturnType<typeof useLaunch>
