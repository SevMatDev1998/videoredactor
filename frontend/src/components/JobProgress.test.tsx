import { render, screen } from '@testing-library/react'
import { expect, test } from 'vitest'
import { makeJob } from '../test/fakes'
import { JobProgress } from './JobProgress'

test('names the stage after the kind of job', () => {
  const { rerender } = render(<JobProgress job={makeJob({ status: 'processing' })} />)
  expect(screen.getByText('Распознавание')).toBeInTheDocument()

  rerender(<JobProgress job={makeJob({ kind: 'voiceover', status: 'processing' })} />)
  expect(screen.getByText('Озвучка')).toBeInTheDocument()

  rerender(<JobProgress job={makeJob({ kind: 'download', status: 'processing' })} />)
  expect(screen.getByText('Подготовка видео')).toBeInTheDocument()

  const source_url = 'https://youtu.be/jNQXAC9IVRw'
  rerender(<JobProgress job={makeJob({ kind: 'download', status: 'processing', source_url })} />)
  expect(screen.getByText('Скачивание')).toBeInTheDocument()

  rerender(<JobProgress job={makeJob({ kind: 'scan', status: 'processing' })} />)
  expect(screen.getByText('Поиск текста и лого')).toBeInTheDocument()

  rerender(<JobProgress job={makeJob({ kind: 'cleanup', status: 'processing' })} />)
  expect(screen.getByText('Чистка')).toBeInTheDocument()

  rerender(<JobProgress job={makeJob({ kind: 'edit', status: 'processing' })} />)
  expect(screen.getByText('Монтаж')).toBeInTheDocument()
})
