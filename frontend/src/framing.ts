import type { Frame, Rect } from './api/client'

export interface Size {
  width: number
  height: number
}

export const OUTPUT_WIDTH = 1080
export const ZOOM_LIMITS = { min: 1, max: 2 }
const ASPECT = 9 / 16
export const OUTPUT_HEIGHT = 1920
const SMALLEST_SOURCE_WIDTH = 540

const clamp = (value: number, low: number, high: number) => Math.min(Math.max(value, low), high)

const aspectOf = (area: number) => OUTPUT_WIDTH / area

function boxOfWidth(
  size: Size,
  width: number,
  center: { x: number; y: number },
  area: number,
): Rect {
  const aspect = aspectOf(area)
  const largest = Math.min(1, (size.height * aspect) / size.width)
  const smallest = Math.min(SMALLEST_SOURCE_WIDTH / size.width, largest)
  const w = clamp(width, smallest, largest)
  const h = (w * size.width) / aspect / size.height
  return {
    x: clamp(center.x - w / 2, 0, 1 - w),
    y: clamp(center.y - h / 2, 0, 1 - h),
    w,
    h,
  }
}

export function startBox(size: Size, area = OUTPUT_HEIGHT): Rect {
  return boxOfWidth(size, 1, { x: 0.5, y: 0.5 }, area)
}

export function moveBox(box: Rect, dx: number, dy: number): Rect {
  return {
    ...box,
    x: clamp(box.x + dx, 0, 1 - box.w),
    y: clamp(box.y + dy, 0, 1 - box.h),
  }
}

export function resizeBox(box: Rect, size: Size, width: number, area = OUTPUT_HEIGHT): Rect {
  return boxOfWidth(size, width, { x: box.x + box.w / 2, y: box.y + box.h / 2 }, area)
}

export function fitVideoTop(size: Size, zoom: number): number {
  const height = OUTPUT_WIDTH / ASPECT
  const scale = Math.min(OUTPUT_WIDTH / size.width, height / size.height) * zoom
  return (height - Math.min(size.height * scale, height)) / 2
}

export function sharperSize(size: Size, bestHeight: number | null | undefined): Size {
  if (!bestHeight || bestHeight <= size.height) return size
  const scale = bestHeight / size.height
  return { width: size.width * scale, height: bestHeight }
}

export function sourceWidth(
  frame: Frame,
  zoom: number,
  crop: Rect | null,
  size: Size,
  area = OUTPUT_HEIGHT,
): number {
  if (frame === 'manual') return (crop?.w ?? 1) * size.width
  if (frame === 'fit') {
    const scale = Math.min(OUTPUT_WIDTH / size.width, area / size.height)
    return Math.min(size.width, OUTPUT_WIDTH / (scale * zoom))
  }
  return Math.min(size.width, size.height * aspectOf(area)) / zoom
}
