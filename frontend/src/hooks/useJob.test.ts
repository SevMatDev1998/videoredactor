import { renderHook, waitFor } from '@testing-library/react'
import { expect, test } from 'vitest'
import { jsonResponse, makeJob, stubFetch, wait } from '../test/fakes'
import { useJob } from './useJob'

test('polls until the job is done and then stops', async () => {
  const fetchMock = stubFetch(
    jsonResponse(makeJob({ status: 'processing', progress: 0.3 })),
    jsonResponse(makeJob({ status: 'processing', progress: 0.6 })),
    jsonResponse(makeJob({ status: 'done', progress: 1 })),
  )
  const { result } = renderHook(() => useJob('job1', 5))

  await waitFor(() => expect(result.current.job?.status).toBe('done'))
  await wait(30)
  expect(fetchMock).toHaveBeenCalledTimes(3)
  expect(fetchMock.mock.calls[0]?.[0]).toBe('/api/jobs/job1')
})

test('stops polling when the job failed', async () => {
  const fetchMock = stubFetch(jsonResponse(makeJob({ status: 'failed', error: 'boom' })))
  const { result } = renderHook(() => useJob('job1', 5))

  await waitFor(() => expect(result.current.job?.error).toBe('boom'))
  await wait(30)
  expect(fetchMock).toHaveBeenCalledTimes(1)
})

test('reports a lost job on 404 and stops polling', async () => {
  const fetchMock = stubFetch(jsonResponse({ detail: 'Задача не найдена' }, 404))
  const { result } = renderHook(() => useJob('job1', 5))

  await waitFor(() =>
    expect(result.current.error).toBe('Задача не найдена. Возможно, сервер был перезапущен.'),
  )
  await wait(30)
  expect(fetchMock).toHaveBeenCalledTimes(1)
})

test('does nothing without a job id', async () => {
  const fetchMock = stubFetch(jsonResponse(makeJob()))
  const { result } = renderHook(() => useJob(null, 5))

  await wait(30)
  expect(fetchMock).not.toHaveBeenCalled()
  expect(result.current.job).toBeNull()
})

test('stops polling after unmount', async () => {
  const fetchMock = stubFetch(jsonResponse(makeJob({ status: 'processing' })))
  const { unmount } = renderHook(() => useJob('job1', 5))

  await waitFor(() => expect(fetchMock).toHaveBeenCalled())
  unmount()
  const callsAtUnmount = fetchMock.mock.calls.length
  await wait(30)
  expect(fetchMock.mock.calls.length).toBe(callsAtUnmount)
})
