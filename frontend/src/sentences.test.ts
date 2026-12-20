import { expect, test } from 'vitest'
import type { Word } from './api/client'
import { heardShare, isHeard, nextPiece, snapEnd, snapStart } from './sentences'

const words: Word[] = [
  { start: 10, end: 10.4, text: 'so' },
  { start: 10.5, end: 11, text: 'yeah.' },
  { start: 12, end: 12.4, text: 'Life' },
  { start: 12.5, end: 12.9, text: 'is' },
  { start: 13, end: 13.6, text: 'long.' },
  { start: 14, end: 14.3, text: 'You' },
  { start: 14.4, end: 15, text: 'choose!' },
  { start: 18, end: 18.5, text: 'Then' },
  { start: 18.6, end: 19, text: 'pause' },
]

test('moves the start back to the beginning of the sentence it falls in', () => {
  expect(snapStart(words, 12.6)).toBeCloseTo(11.85)
  expect(snapStart(words, 10.7)).toBeCloseTo(9.85)
})

test('moves the start forward when the next sentence is closer', () => {
  expect(snapStart(words, 13.5)).toBeCloseTo(13.85)
})

test('treats a long pause as the end of a sentence', () => {
  expect(snapStart(words, 18.7)).toBeCloseTo(17.85)
})

test('moves the end to the end of the nearest sentence after the start', () => {
  expect(snapEnd(words, 14.2, 12)).toBeCloseTo(13.9)
  expect(snapEnd(words, 14.8, 12)).toBeCloseTo(15.3)
  expect(snapEnd(words, 13.2, 12)).toBeCloseTo(13.9)
  expect(snapEnd(words, 12.5, 12)).toBeCloseTo(13.9)
})

test('leaves the time alone without words nearby', () => {
  expect(snapStart(words, 60)).toBe(60)
  expect(snapEnd(words, 60, 50)).toBe(60)
  expect(snapStart([], 12)).toBe(12)
})

test('never pads past the next word or below zero', () => {
  const close: Word[] = [
    { start: 0.05, end: 0.5, text: 'Go.' },
    { start: 0.55, end: 1, text: 'Now.' },
  ]
  expect(snapStart(close, 0.1)).toBe(0)
  expect(snapEnd(close, 0.5, 0)).toBeCloseTo(0.55)
})

test('knows which part of the video is heard', () => {
  const heard: [number, number][] = [
    [0, 100],
    [200, 300],
  ]
  expect(isHeard(heard, 10, 50)).toBe(true)
  expect(isHeard(heard, 90, 210)).toBe(false)
  expect(heardShare(heard, 400)).toBeCloseTo(0.5)
})

test('hears around the selection first, then the closest missing piece', () => {
  expect(nextPiece([], 3600, { start: 600, end: 630 })).toEqual([480, 750])
  expect(nextPiece([[480, 750]], 3600, { start: 600, end: 630 })).toEqual([750, 1050])
  expect(nextPiece([[0, 3500]], 3600, { start: 600, end: 630 })).toEqual([3500, 3600])
  expect(nextPiece([[0, 3600]], 3600, null)).toBeNull()
  expect(nextPiece([], 100, null)).toEqual([0, 100])
})
