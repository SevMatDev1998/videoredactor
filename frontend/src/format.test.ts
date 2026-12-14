import { expect, test } from 'vitest'
import { parseTime } from './format'

test.each([
  ['75', 75],
  ['1:15', 75],
  ['01:01:15.5', 3675.5],
  [' 12.25 ', 12.25],
  ['0', 0],
])('parses %s', (text, seconds) => {
  expect(parseTime(text)).toBe(seconds)
})

test.each(['', 'abc', '1:75', '1::2', '-3', '1:2:3:4'])('rejects %s', (text) => {
  expect(parseTime(text)).toBeNull()
})
