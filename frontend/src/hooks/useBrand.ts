import { useEffect, useState } from 'react'
import { getBrand, getBrandLogo, saveBrand } from '../api/client'
import { renderBrand, type BrandLook } from '../brand'

const DEFAULT_LOOK: BrandLook = { name: '', place: 'bottom', size: 0.15, opacity: 0.9 }

interface Logo {
  file: File
  image: ImageBitmap
}

const readLogo = async (file: File): Promise<Logo> => ({
  file,
  image: await createImageBitmap(file),
})

async function loadBrand() {
  const brand = await getBrand()
  if (!brand) return null
  const { logo_name: logoName, ...look } = brand
  return { look, logo: logoName ? await readLogo(await getBrandLogo(logoName)) : null }
}

export function useBrand() {
  const [look, setLook] = useState(DEFAULT_LOOK)
  const [logo, setLogo] = useState<Logo | null>(null)
  const [changed, setChanged] = useState(false)
  const [loading, setLoading] = useState(true)
  const [problem, setProblem] = useState<'load' | 'logo' | null>(null)

  useEffect(() => {
    let cancelled = false
    loadBrand()
      .then((saved) => {
        if (cancelled || !saved) return
        setLook(saved.look)
        setLogo(saved.logo)
      })
      .catch(() => {
        if (!cancelled) setProblem('load')
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [])

  const change = (changes: Partial<BrandLook>) => {
    setLook((current) => ({ ...current, ...changes }))
    setChanged(true)
  }

  const chooseLogo = async (file: File | null) => {
    try {
      setLogo(file && (await readLogo(file)))
      setProblem(null)
      setChanged(true)
    } catch {
      setProblem('logo')
    }
  }

  const save = async () => {
    if (!changed) return
    await saveBrand(look, logo?.file ?? null)
    setChanged(false)
  }

  return {
    look,
    logo,
    loading,
    problem,
    filled: Boolean(logo || look.name.trim()),
    change,
    chooseLogo,
    save,
    render: (shift = 0) => renderBrand(look, logo?.image ?? null, shift),
  }
}

export type BrandEditor = ReturnType<typeof useBrand>
