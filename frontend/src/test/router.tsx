import { render, screen } from '@testing-library/react'
import type { ReactElement } from 'react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { JobProbe } from './JobProbe'

export function renderPage(ui: ReactElement, path = '/page') {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path={path} element={ui} />
        <Route path={`${path}/:jobId`} element={<JobProbe />} />
      </Routes>
    </MemoryRouter>,
  )
}

export const findOpenedJob = (id: string) => screen.findByText(`Задача ${id}`)
