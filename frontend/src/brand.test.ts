import { expect, test } from 'vitest'
import { layoutBrand, type BrandLook } from './brand'

const look = (overrides: Partial<BrandLook> = {}): BrandLook => ({
  name: 'maxuplife',
  place: 'top',
  size: 0.2,
  opacity: 1,
  ...overrides,
})

test('keeps the logo proportions and puts the name under it', () => {
  const { logo, name } = layoutBrand(look(), { width: 400, height: 200 }, 5)
  expect(logo.width).toBeCloseTo(216)
  expect(logo.height).toBeCloseTo(108)
  expect(logo.x + logo.width / 2).toBeCloseTo(540)
  expect(name.x).toBe(540)
  expect(name.y - name.fontSize / 2).toBeGreaterThan(logo.y + logo.height)
})

test.each([
  ['top-left', 60],
  ['bottom-right', 1080 - 60 - 216],
] as const)('keeps the %s logo inside the frame', (place, x) => {
  const { logo } = layoutBrand(look({ place }), { width: 100, height: 100 }, 1)
  expect(logo.x).toBeCloseTo(x)
})

test('shrinks a long name to fit the frame', () => {
  const { name } = layoutBrand(look({ size: 0.25 }), null, 25)
  expect(name.fontSize * 25).toBeLessThanOrEqual(960)
})

test('stays above the bottom edge', () => {
  const { name } = layoutBrand(look({ place: 'bottom' }), { width: 100, height: 100 }, 5)
  expect(name.y + name.fontSize / 2).toBeCloseTo(1920 - 250)
})
