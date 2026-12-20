import { expect, test } from 'vitest'
import { fitVideoTop, moveBox, resizeBox, sharperSize, sourceWidth, startBox } from './framing'

const WIDE = { width: 1920, height: 1080 }
const TALL = { width: 1080, height: 1920 }

test('starts with a full height nine by sixteen box in the middle', () => {
  const box = startBox(WIDE)
  expect(box.h).toBe(1)
  expect(box.w * WIDE.width).toBeCloseTo(607.5)
  expect(box.x + box.w / 2).toBeCloseTo(0.5)
  expect(box.y).toBe(0)
})

test('starts with the whole frame of a vertical video', () => {
  expect(startBox(TALL)).toEqual({ x: 0, y: 0, w: 1, h: 1 })
})

test('moves the box but keeps it inside the video', () => {
  const box = startBox(WIDE)
  expect(moveBox(box, 0.1, 0).x).toBeCloseTo(box.x + 0.1)
  expect(moveBox(box, -2, 0).x).toBe(0)
  expect(moveBox(box, 2, 0).x).toBeCloseTo(1 - box.w)
  expect(moveBox(box, 0, 0.5).y).toBe(0)
})

test('resizes the box around its center in nine by sixteen', () => {
  const box = resizeBox(startBox(WIDE), WIDE, 0.3)
  expect(box.w).toBeCloseTo(0.3)
  expect((box.w * WIDE.width) / (box.h * WIDE.height)).toBeCloseTo(9 / 16)
  expect(box.x + box.w / 2).toBeCloseTo(0.5)
  expect(box.y + box.h / 2).toBeCloseTo(0.5)
})

test('never grows the box beyond the video', () => {
  const box = resizeBox(startBox(WIDE), WIDE, 0.9)
  expect(box.h).toBe(1)
  expect(box.w * WIDE.width).toBeCloseTo(607.5)
})

test('never shrinks the box below 540 px of the video', () => {
  expect(resizeBox(startBox(WIDE), WIDE, 0).w * WIDE.width).toBeCloseTo(540)
})

test('keeps a small video whole when the box cannot be that wide', () => {
  const small = { width: 640, height: 360 }
  expect(resizeBox(startBox(small), small, 0).w * small.width).toBeCloseTo(202.5)
})

test('crops from the sharper download when the site has one', () => {
  expect(sourceWidth('fill', 1, null, sharperSize(WIDE, 2160))).toBeCloseTo(1215)
  expect(sharperSize(WIDE, 1080)).toEqual(WIDE)
  expect(sharperSize(WIDE, null)).toEqual(WIDE)
})

test.each([
  ['fit', 1, WIDE, 1920],
  ['fit', 2, WIDE, 960],
  ['fill', 1, WIDE, 607.5],
  ['face', 1.5, WIDE, 405],
  ['fill', 1, TALL, 1080],
  ['fill', 2, TALL, 540],
  ['fit', 1, { width: 1080, height: 1080 }, 1080],
] as const)('%s at zoom %s keeps %s px of width', (frame, zoom, size, width) => {
  expect(sourceWidth(frame, zoom, null, size)).toBeCloseTo(width)
})

test('a manual box keeps the width of the box', () => {
  expect(sourceWidth('manual', 1, { x: 0, y: 0, w: 0.25, h: 0.8 }, WIDE)).toBeCloseTo(480)
})

test('knows where a fitted video starts on the reel', () => {
  expect(fitVideoTop(WIDE, 1)).toBeCloseTo(656.25)
  expect(fitVideoTop(WIDE, 2)).toBeCloseTo(352.5)
  expect(fitVideoTop(TALL, 1)).toBe(0)
})

test('crops for the area under a title bar', () => {
  const area = 1632
  expect(sourceWidth('fill', 1, null, WIDE, area)).toBeCloseTo((1080 * 1080) / 1632)
  const box = startBox(WIDE, area)
  expect((box.w * WIDE.width) / (box.h * WIDE.height)).toBeCloseTo(1080 / 1632)
  const smaller = resizeBox(box, WIDE, 0.3, area)
  expect((smaller.w * WIDE.width) / (smaller.h * WIDE.height)).toBeCloseTo(1080 / 1632)
})

test('a sharper download keeps the wider crop of the title bar above 1080 px', () => {
  expect(sourceWidth('fill', 1, null, sharperSize(WIDE, 2160), 1632)).toBeCloseTo(1429.4, 0)
})
