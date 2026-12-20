import type { Heading } from './api/client'

const WIDTH = 1080
const HEIGHT = 1920
const SIDE = 80
const TOP = 200
const GAP = 40
const PADDING_X = 28
const PADDING_Y = 18
const LINE_HEIGHT = 1.18
const MAX_LINES = 2
const SMALLEST = 40
const STEP = 4
const MAX_WIDTH = WIDTH - 2 * SIDE - 2 * PADDING_X
const FONT_STACK =
  "'Golos Text Variable', 'Apple Color Emoji', 'Segoe UI Emoji', 'Noto Color Emoji', sans-serif"

const BAR_SHARE = 0.15
const BAR_PADDING = 24

export const SUBTITLES_TOP = 1040
export const HEADING_SIZES: Record<Heading['size'], number> = { small: 64, medium: 80, large: 104 }
export const HEADING_COLORS: Record<Heading['color'], string> = {
  white: '#ffffff',
  yellow: '#ffd43b',
}

type Measure = (line: string, size: number) => number

const headingFont = (size: number) => `800 ${size}px ${FONT_STACK}`

const ONLY_EMOJI = /^(?:\p{Extended_Pictographic}|\p{Emoji_Modifier}|\u200d|\ufe0f)+$/u

function units(paragraph: string): string[] {
  return paragraph
    .split(/\s+/)
    .filter(Boolean)
    .reduce<string[]>((joined, word) => {
      const last = joined.at(-1)
      if (last !== undefined && ONLY_EMOJI.test(word)) joined[joined.length - 1] = `${last} ${word}`
      else joined.push(word)
      return joined
    }, [])
}

function wrapAt(text: string, measure: Measure, size: number): string[] {
  return text.split('\n').flatMap((paragraph) => {
    const lines: string[] = []
    for (const word of units(paragraph)) {
      const last = lines.at(-1)
      if (last !== undefined && measure(`${last} ${word}`, size) <= MAX_WIDTH) {
        lines[lines.length - 1] = `${last} ${word}`
      } else {
        lines.push(word)
      }
    }
    return lines
  })
}

export function wrapHeading(
  text: string,
  measure: Measure,
  wanted: number,
): { lines: string[]; size: number } {
  for (let size = wanted; size > SMALLEST; size -= STEP) {
    const lines = wrapAt(text.trim(), measure, size)
    const fits = lines.every((line) => measure(line, size) <= MAX_WIDTH)
    if (lines.length <= MAX_LINES && fits) return { lines, size }
  }
  return { lines: wrapAt(text.trim(), measure, SMALLEST).slice(0, MAX_LINES), size: SMALLEST }
}

const blockHeight = (lines: number, size: number) => lines * size * LINE_HEIGHT + 2 * PADDING_Y

export function headingBand({ lines, size }: { lines: number; size: number }): number {
  const needed = blockHeight(lines, size) + 2 * BAR_PADDING
  return Math.ceil(Math.max(HEIGHT * BAR_SHARE, needed) / 2) * 2
}

export function layoutHeading(
  lineCount: number,
  size: number,
  place: Heading['place'],
  avoidBottom: number | null,
  videoTop: number | null = null,
  offset: number | null = null,
) {
  const lineHeight = size * LINE_HEIGHT
  const height = blockHeight(lineCount, size)
  if (place === 'bar') {
    const band = headingBand({ lines: lineCount, size })
    return { top: (band - height) / 2, height, lineHeight }
  }
  const ceiling = Math.max(TOP, (avoidBottom ?? 0) + GAP)
  const above = videoTop === null ? null : videoTop - GAP
  const floor = above !== null && above - ceiling >= height ? above : SUBTITLES_TOP
  const room = Math.max(0, floor - height - ceiling)
  const share = offset ?? (place === 'top' ? 0 : 0.5)
  return { top: Math.min(ceiling + share * room, floor - height), height, lineHeight }
}

export interface HeadingRoom {
  avoidBottom: number | null
  videoTop: number | null
}

const ROUGH_GLYPH = 0.56

function measurer(context: CanvasRenderingContext2D | null): Measure {
  return (line, size) => {
    if (!context) return [...line].length * size * ROUGH_GLYPH
    context.font = headingFont(size)
    return context.measureText(line).width
  }
}

export function bandOf(look: Heading): number {
  if (look.place !== 'bar' || !look.text.trim()) return 0
  const context = document.createElement('canvas').getContext('2d')
  const { lines, size } = wrapHeading(look.text, measurer(context), HEADING_SIZES[look.size])
  return headingBand({ lines: lines.length, size })
}

export function paintHeading(canvas: HTMLCanvasElement, look: Heading, room: HeadingRoom): void {
  canvas.width = WIDTH
  canvas.height = HEIGHT
  const context = canvas.getContext('2d')
  if (!context) return
  const { lines, size } = wrapHeading(look.text, measurer(context), HEADING_SIZES[look.size])
  const { top, height, lineHeight } = layoutHeading(
    lines.length,
    size,
    look.place,
    room.avoidBottom,
    room.videoTop,
    look.offset ?? null,
  )
  context.font = headingFont(size)
  context.textAlign = 'center'
  context.textBaseline = 'middle'
  if (look.box) {
    const width = Math.max(...lines.map((line) => context.measureText(line).width)) + 2 * PADDING_X
    context.fillStyle = 'rgba(0, 0, 0, 0.55)'
    context.beginPath()
    context.roundRect((WIDTH - width) / 2, top, width, height, 18)
    context.fill()
  }
  lines.forEach((line, index) => {
    const y = top + PADDING_Y + lineHeight * (index + 0.5)
    if (!look.box) {
      context.lineWidth = size * 0.14
      context.lineJoin = 'round'
      context.strokeStyle = 'rgba(0, 0, 0, 0.85)'
      context.strokeText(line, WIDTH / 2, y, MAX_WIDTH)
    }
    context.fillStyle = HEADING_COLORS[look.color]
    context.fillText(line, WIDTH / 2, y, MAX_WIDTH)
  })
}

export async function loadHeadingFont(text: string): Promise<void> {
  await document.fonts.load(headingFont(80), text)
}

export async function renderHeading(look: Heading, room: HeadingRoom): Promise<File> {
  await loadHeadingFont(look.text)
  const canvas = document.createElement('canvas')
  paintHeading(canvas, look, room)
  const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, 'image/png'))
  if (!blob) throw new Error('canvas.toBlob failed')
  return new File([blob], 'heading.png', { type: 'image/png' })
}
