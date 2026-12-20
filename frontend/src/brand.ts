import type { Brand } from './api/client'

const WIDTH = 1080
const HEIGHT = 1920
const SIDE = 60
const TOP = 220
const BOTTOM = 250
const GAP = 14
const NAME_SHARE = 0.26
const NAME_ALONE_SHARE = 0.4
const FONT = "'Golos Text Variable', sans-serif"

export type BrandLook = Pick<Brand, 'name' | 'place' | 'size' | 'opacity'>
type Size = Pick<ImageBitmap, 'width' | 'height'>

const nameFont = (size: number) => `600 ${size}px ${FONT}`

export function layoutBrand(
  look: BrandLook,
  logo: Size | null,
  widthPerPixel: number,
  shift = 0,
) {
  const box = look.size * WIDTH
  const scale = logo ? Math.min(box / logo.width, box / logo.height) : 0
  const logoWidth = (logo?.width ?? 0) * scale
  const logoHeight = (logo?.height ?? 0) * scale
  const wanted = box * (logo ? NAME_SHARE : NAME_ALONE_SHARE)
  const fontSize = widthPerPixel ? Math.min(wanted, (WIDTH - 2 * SIDE) / widthPerPixel) : 0
  const gap = logo && fontSize ? GAP : 0
  const width = Math.max(logoWidth, widthPerPixel * fontSize)
  const height = logoHeight + gap + fontSize
  const top = look.place.startsWith('top') ? TOP + shift : HEIGHT - BOTTOM - height
  const center = look.place.endsWith('left')
    ? SIDE + width / 2
    : look.place.endsWith('right')
      ? WIDTH - SIDE - width / 2
      : WIDTH / 2
  return {
    logo: { x: center - logoWidth / 2, y: top, width: logoWidth, height: logoHeight },
    name: { x: center, y: top + logoHeight + gap + fontSize / 2, fontSize },
  }
}

export function brandBottom(look: BrandLook, logo: Size | null, shift = 0): number | null {
  if (!look.place.startsWith('top')) return null
  const name = look.name.trim()
  const context = name ? document.createElement('canvas').getContext('2d') : null
  if (context) context.font = nameFont(100)
  const perPixel = context ? context.measureText(name).width / 100 : 0
  const layout = layoutBrand(look, logo, perPixel, shift)
  return layout.name.fontSize
    ? layout.name.y + layout.name.fontSize / 2
    : layout.logo.y + layout.logo.height
}

export async function loadBrandFont(name: string): Promise<void> {
  await document.fonts.load(nameFont(40), name)
}

export function paintBrand(
  canvas: HTMLCanvasElement,
  look: BrandLook,
  logo: ImageBitmap | null,
  shift = 0,
): void {
  canvas.width = WIDTH
  canvas.height = HEIGHT
  const context = canvas.getContext('2d')
  if (!context) return
  const name = look.name.trim()
  context.font = nameFont(100)
  const layout = layoutBrand(look, logo, context.measureText(name).width / 100, shift)
  context.globalAlpha = look.opacity
  context.imageSmoothingQuality = 'high'
  context.shadowColor = 'rgba(0, 0, 0, 0.45)'
  context.shadowBlur = 12
  if (logo) {
    const { x, y, width, height } = layout.logo
    context.drawImage(logo, x, y, width, height)
  }
  if (name) {
    context.font = nameFont(layout.name.fontSize)
    context.fillStyle = '#ffffff'
    context.textAlign = 'center'
    context.textBaseline = 'middle'
    context.fillText(name, layout.name.x, layout.name.y)
  }
}

export async function renderBrand(
  look: BrandLook,
  logo: ImageBitmap | null,
  shift = 0,
): Promise<File> {
  await loadBrandFont(look.name)
  const canvas = document.createElement('canvas')
  paintBrand(canvas, look, logo, shift)
  const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, 'image/png'))
  if (!blob) throw new Error('canvas.toBlob failed')
  return new File([blob], 'brand.png', { type: 'image/png' })
}
