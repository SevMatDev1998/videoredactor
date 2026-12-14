import { render, screen } from '@testing-library/react'
import { expect, test } from 'vitest'
import { CleanModeSelect } from './CleanModeSelect'

test('names the modes by quality from high to low', () => {
  render(<CleanModeSelect value="quality" disabled={false} onChange={() => {}} />)
  const names = screen.getAllByRole('option').map((option) => option.textContent)
  expect(names).toEqual([
    'Высокое качество: чище всего, самое медленное',
    'Среднее качество: хорошо и не так долго',
    'Низкое качество: за секунды, может остаться пятно',
  ])
})
