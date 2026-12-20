import { screen } from '@testing-library/react'
import type { UserEvent } from '@testing-library/user-event'
import { vi } from 'vitest'
import type { Job, TextReader } from '../api/client'

export function makeJob(overrides: Partial<Job> = {}): Job {
  return {
    id: 'job1',
    kind: 'transcript',
    status: 'queued',
    progress: 0,
    language: 'auto',
    diarize: false,
    translate_to: null,
    detected_language: null,
    text: '',
    segments: [],
    regions: [],
    clean: false,
    clean_mode: 'quality',
    text_reader: 'vision',
    script: '',
    branded: false,
    remove_music: false,
    captions: false,
    frame: 'fit',
    zoom: 1,
    words: [],
    heard: [],
    own_place: 'end',
    crossfade: true,
    error: null,
    ...overrides,
  }
}

export function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

export const TEXT_READERS: TextReader[] = ['vision', 'rapid']

export function stubFetch(...responses: Response[]) {
  const queue = [...responses]
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    void input
    void init
    const next = queue.length > 1 ? queue.shift() : queue[0]
    if (!next) throw new Error('no response stubbed')
    return next.clone()
  })
  vi.stubGlobal('fetch', (input: RequestInfo | URL, init?: RequestInit) => {
    if (input === '/api/text-readers') return Promise.resolve(jsonResponse(TEXT_READERS))
    if (input === '/api/instagram') return Promise.resolve(jsonResponse(null))
    if (input === '/api/brand' && !init) return Promise.resolve(jsonResponse(null))
    if (input === '/api/editor') return Promise.resolve(jsonResponse(null))
    return fetchMock(input, init)
  })
  return fetchMock
}

export const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

export function youtubeResponses(title: string, mode: Job['download_mode'] = 'video'): Response[] {
  const download = makeJob({ id: 'yt1', kind: 'download', download_mode: mode, title })
  return [
    jsonResponse(download, 202),
    jsonResponse({ ...download, status: 'done', progress: 1 }),
    new Response('movie'),
  ]
}

export async function loadFromYoutube(
  user: UserEvent,
  scope: Pick<typeof screen, 'getByLabelText' | 'getByRole'> = screen,
) {
  await user.type(scope.getByLabelText('Ссылка на видео'), 'https://youtu.be/jNQXAC9IVRw')
  await user.click(scope.getByRole('button', { name: 'Загрузить по ссылке' }))
}
