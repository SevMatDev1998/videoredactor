import { expect, test } from 'vitest'
import { moveBox, resizeBox, sourceWidth, startBox } from './framing'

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
  const box = resizeBox(startBox(WIDE), WIDE, 0.1)
  expect(box.w).toBeCloseTo(0.1)
  expect((box.w * WIDE.width) / (box.h * WIDE.height)).toBeCloseTo(9 / 16)
  expect(box.x + box.w / 2).toBeCloseTo(0.5)
  expect(box.y + box.h / 2).toBeCloseTo(0.5)
})

test('never grows the box beyond the video', () => {
  const box = resizeBox(startBox(WIDE), WIDE, 0.9)
  expect(box.h).toBe(1)
  expect(box.w * WIDE.width).toBeCloseTo(607.5)
})

test('never shrinks the box to nothing', () => {
  expect(resizeBox(startBox(WIDE), WIDE, 0).w).toBeGreaterThan(0.05)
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
