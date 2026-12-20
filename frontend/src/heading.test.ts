import { expect, test } from 'vitest'
import { HEADING_SIZES, SUBTITLES_TOP, headingBand, layoutHeading, wrapHeading } from './heading'

const measure = (line: string, size: number) => [...line].length * size * 0.5

test('keeps a short title on one line', () => {
  expect(wrapHeading('The game of life 🎭', measure, 80)).toEqual({
    lines: ['The game of life 🎭'],
    size: 80,
  })
})

test('breaks a longer title into two lines', () => {
  const { lines, size } = wrapHeading('Ignorance is a choice you make every day', measure, 80)
  expect(lines).toEqual(['Ignorance is a choice', 'you make every day'])
  expect(size).toBe(80)
})

test('shrinks a title that does not fit in two lines', () => {
  const text = 'With so much information out there ignorance is a choice and nothing else'
  const { lines, size } = wrapHeading(text, measure, 104)
  expect(lines).toHaveLength(2)
  expect(size).toBeLessThan(104)
  expect(Math.max(...lines.map((line) => measure(line, size)))).toBeLessThanOrEqual(864)
})

test('keeps the lines the author wrote', () => {
  expect(wrapHeading('Life is long\nchoose well', measure, 64).lines).toEqual([
    'Life is long',
    'choose well',
  ])
})

test('puts a top title under the safe margin or under a logo', () => {
  expect(layoutHeading(1, 80, 'top', null).top).toBe(200)
  expect(layoutHeading(1, 80, 'top', 420).top).toBe(460)
})

test('puts a centered title in the free space above the subtitles', () => {
  const { top, height } = layoutHeading(2, HEADING_SIZES.medium, 'center', null)
  expect(top).toBeGreaterThan(200)
  expect(top + height).toBeLessThan(SUBTITLES_TOP)
  expect(top + height / 2).toBeCloseTo((200 + SUBTITLES_TOP) / 2)
})

test('never lets the title reach the subtitles', () => {
  const { top, height } = layoutHeading(2, 104, 'top', 900)
  expect(top + height).toBeLessThanOrEqual(SUBTITLES_TOP)
})

test('keeps an emoji with the word before it', () => {
  const { lines } = wrapHeading('Stop forcing people 🕊️ Let them.', measure, 104)
  expect(lines).toHaveLength(2)
  expect(lines.some((line) => line.startsWith('🕊️'))).toBe(false)
  expect(lines.join(' ')).toContain('people 🕊️')
})

test('puts a centered title in the blurred band above a fitted video', () => {
  const { top, height } = layoutHeading(2, HEADING_SIZES.medium, 'center', null, 656)
  expect(top).toBeGreaterThanOrEqual(200)
  expect(top + height).toBeLessThanOrEqual(616)
  expect(top + height / 2).toBeCloseTo((200 + 616) / 2)
})

test('falls back to the space above the subtitles when the band is too thin', () => {
  const { top, height } = layoutHeading(2, HEADING_SIZES.large, 'center', 420, 500)
  expect(top).toBeGreaterThanOrEqual(460)
  expect(top + height).toBeLessThanOrEqual(SUBTITLES_TOP)
})

test('reserves a bar of 15% for a one line title and grows it for two big lines', () => {
  expect(headingBand({ lines: 1, size: HEADING_SIZES.medium })).toBe(288)
  expect(headingBand({ lines: 2, size: HEADING_SIZES.large })).toBeGreaterThan(288)
})

test('centers the title inside its bar', () => {
  const { top, height } = layoutHeading(1, HEADING_SIZES.medium, 'bar', 420)
  expect(top + height / 2).toBeCloseTo(144)
})

test('the height slider moves the title between the logo and the subtitles', () => {
  const high = layoutHeading(1, 80, 'top', 420, null, 0)
  const low = layoutHeading(1, 80, 'top', 420, null, 1)
  const middle = layoutHeading(1, 80, 'center', 420, null, 0.5)
  expect(high.top).toBe(460)
  expect(low.top + low.height).toBe(SUBTITLES_TOP)
  expect(middle.top).toBeCloseTo((460 + SUBTITLES_TOP - middle.height) / 2)
})
