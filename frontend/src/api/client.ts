import type { components, operations } from './schema'
import i18n from '../i18n'
import type { TimeRange } from '../format'

export type Job = components['schemas']['Job']
export type Language = Job['language']
export type Segment = Job['segments'][number]
export type Word = Job['words'][number]
export type Heard = Job['heard']
export type TargetLanguage = NonNullable<Job['translate_to']>
export type JobOptions = Pick<Job, 'language' | 'diarize' | 'translate_to'>
export type ExportFormat =
  operations['download_api_jobs__job_id___export_format__get']['parameters']['path']['export_format']

type ErrorBody = Partial<components['schemas']['HTTPValidationError']> | { detail?: string }

export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

export const LOGGED_OUT_EVENT = 'vt-logged-out'

async function request(url: string, init?: RequestInit): Promise<Response> {
  let response: Response
  try {
    response = await fetch(url, init)
  } catch {
    throw new ApiError(0, i18n.t('errors.offline'))
  }
  if (response.status === 401 && url !== '/api/login') {
    window.dispatchEvent(new Event(LOGGED_OUT_EVENT))
  }
  if (!response.ok) {
    const body = (await response.json().catch(() => ({}))) as ErrorBody
    const message =
      typeof body.detail === 'string'
        ? body.detail
        : i18n.t('errors.server', { status: response.status })
    throw new ApiError(response.status, message)
  }
  return response
}

async function requestJob(url: string, init?: RequestInit): Promise<Job> {
  return (await (await request(url, init)).json()) as Job
}

export async function logIn(login: string, password: string): Promise<void> {
  const body = new FormData()
  body.append('login', login)
  body.append('password', password)
  await request('/api/login', { method: 'POST', body })
}

export async function logOut(): Promise<void> {
  await request('/api/logout', { method: 'POST' })
}

export function createJob(file: File, options: JobOptions): Promise<Job> {
  const body = new FormData()
  body.append('file', file)
  body.append('language', options.language)
  body.append('diarize', String(options.diarize))
  if (options.translate_to) body.append('translate_to', options.translate_to)
  return requestJob('/api/jobs', { method: 'POST', body })
}

export function createSpeech(sourceId: string, start: number, end: number): Promise<Job> {
  const body = new FormData()
  body.append('source_job', sourceId)
  body.append('start', String(start))
  body.append('end', String(end))
  return requestJob('/api/speech', { method: 'POST', body })
}

export function getJob(id: string): Promise<Job> {
  return requestJob(`/api/jobs/${encodeURIComponent(id)}`)
}

export function downloadUrl(id: string, format: ExportFormat, original = false): string {
  const url = `/api/jobs/${encodeURIComponent(id)}/${format}`
  return original ? `${url}?original=true` : url
}

export function createReel(
  video: File,
  image: File,
  translateTo: TargetLanguage | null,
): Promise<Job> {
  const body = new FormData()
  body.append('video', video)
  body.append('image', image)
  if (translateTo) body.append('translate_to', translateTo)
  return requestJob('/api/reels', { method: 'POST', body })
}

export function videoUrl(id: string): string {
  return `/api/jobs/${encodeURIComponent(id)}/video`
}

export function createClip(
  video: File | Job,
  start: number,
  end: number,
  translateTo: TargetLanguage | null,
  music: MusicChoice | null,
): Promise<Job> {
  const body = new FormData()
  if (video instanceof File) body.append('video', video)
  else body.append('source_job', video.id)
  if (translateTo) body.append('translate_to', translateTo)
  appendMusic(body, music)
  body.append('start', String(start))
  body.append('end', String(end))
  return requestJob('/api/clips', { method: 'POST', body })
}

export type Voice = NonNullable<Job['voice']>

export interface MusicChoice extends TimeRange {
  file: File
  volume: number
}

function appendMusic(body: FormData, music: MusicChoice | null) {
  if (!music) return
  body.append('music', music.file)
  body.append('music_volume', String(music.volume))
  if (music.start !== undefined) body.append('music_start', String(music.start))
  if (music.end !== undefined) body.append('music_end', String(music.end))
}

export function createVoiceover(
  background: File,
  speech: { text: string; voice: Voice } | { sound: File },
  captions: boolean,
  music: MusicChoice | null,
  piece: TimeRange = {},
): Promise<Job> {
  const body = new FormData()
  body.append('image', background)
  if (piece.start !== undefined) body.append('background_start', String(piece.start))
  if (piece.end !== undefined) body.append('background_end', String(piece.end))
  if ('sound' in speech) body.append('sound', speech.sound)
  else {
    body.append('text', speech.text)
    body.append('voice', speech.voice)
  }
  body.append('captions', String(captions))
  appendMusic(body, music)
  return requestJob('/api/voiceovers', { method: 'POST', body })
}

export function voiceSampleUrl(voice: Voice): string {
  return `/api/voices/${encodeURIComponent(voice)}/sample`
}

export type DownloadMode = NonNullable<Job['download_mode']>

export function createDownload(url: string, mode: DownloadMode): Promise<Job> {
  const body = new FormData()
  body.append('url', url)
  body.append('mode', mode)
  return requestJob('/api/downloads', { method: 'POST', body })
}

export function uploadSource(video: File): Promise<Job> {
  const body = new FormData()
  body.append('video', video)
  return requestJob('/api/sources', { method: 'POST', body })
}

export type Track =
  operations['download_track_api_jobs__job_id__tracks__track__get']['parameters']['path']['track']

export function createSplit(file: File): Promise<Job> {
  const body = new FormData()
  body.append('file', file)
  return requestJob('/api/splits', { method: 'POST', body })
}

export function trackUrl(id: string, track: Track): string {
  return `/api/jobs/${encodeURIComponent(id)}/tracks/${track}`
}

export type Region = Job['regions'][number]

export type TextReader = Job['text_reader']

export function getTextReaders(): Promise<TextReader[]> {
  return request('/api/text-readers').then((response) => response.json() as Promise<TextReader[]>)
}

export function createScan(
  video: File,
  mode: CleanMode,
  reader: TextReader | undefined,
): Promise<Job> {
  const body = new FormData()
  body.append('video', video)
  body.append('mode', mode)
  if (reader) body.append('reader', reader)
  return requestJob('/api/cleanups/scan', { method: 'POST', body })
}

export type CleanMode = Job['clean_mode']
export type Frame = Job['frame']
export type Rect = components['schemas']['Rect']
export type Heading = components['schemas']['Heading']

export function createCleanup(source: Job, regions: Region[], mode: CleanMode): Promise<Job> {
  const body = new FormData()
  body.append('source_job', source.id)
  body.append('regions', JSON.stringify(regions))
  body.append('mode', mode)
  return requestJob('/api/cleanups', { method: 'POST', body })
}

export type EditOptions = Pick<Job, 'translate_to' | 'clean' | 'clean_mode' | 'voice'> &
  Partial<
    Pick<
      Job,
      | 'text_reader'
      | 'text'
      | 'remove_music'
      | 'frame'
      | 'zoom'
      | 'crop'
      | 'heading'
      | 'own_video'
      | 'own_place'
      | 'crossfade'
      | 'own_start'
      | 'own_end'
    >
  >

export function createEdit(
  source: Job,
  start: number,
  end: number,
  options: EditOptions,
  music: MusicChoice | null,
  brand: File | null = null,
  headingLayer: File | null = null,
): Promise<Job> {
  const body = new FormData()
  body.append('source_job', source.id)
  body.append('start', String(start))
  body.append('end', String(end))
  body.append('clean', String(options.clean))
  if (options.clean) body.append('clean_mode', options.clean_mode)
  if (options.clean && options.text_reader) body.append('reader', options.text_reader)
  if (options.translate_to) body.append('translate_to', options.translate_to)
  if (options.voice) body.append('voice', options.voice)
  if (options.text) body.append('text', options.text)
  if (options.remove_music) body.append('remove_music', 'true')
  if (options.frame && options.frame !== 'fit') body.append('frame', options.frame)
  if (options.zoom && options.zoom !== 1) body.append('zoom', String(options.zoom))
  if (options.frame === 'manual' && options.crop) body.append('crop', JSON.stringify(options.crop))
  appendMusic(body, music)
  if (brand) body.append('brand', brand)
  if (options.own_video) {
    body.append('own_video', options.own_video)
    body.append('own_place', options.own_place ?? 'end')
    body.append('crossfade', String(options.crossfade ?? true))
    if (options.own_start != null) body.append('own_start', String(options.own_start))
    if (options.own_end != null) body.append('own_end', String(options.own_end))
  }
  if (options.heading && headingLayer) {
    body.append('heading', JSON.stringify(options.heading))
    body.append('heading_layer', headingLayer)
  }
  return requestJob('/api/edits', { method: 'POST', body })
}

export type Brand = components['schemas']['Brand']

export async function getBrand(): Promise<Brand | null> {
  return (await (await request('/api/brand')).json()) as Brand | null
}

export async function getBrandLogo(name: string): Promise<File> {
  const response = await request('/api/brand/logo')
  return new File([await response.arrayBuffer()], name, {
    type: response.headers.get('Content-Type') ?? 'image/png',
  })
}

export async function saveBrand(brand: Omit<Brand, 'logo_name'>, logo: File | null): Promise<void> {
  const body = new FormData()
  body.append('name', brand.name)
  body.append('place', brand.place)
  body.append('size', String(brand.size))
  body.append('opacity', String(brand.opacity))
  if (logo) body.append('logo', logo)
  await request('/api/brand', { method: 'POST', body })
}

export async function getCurrentEdit(): Promise<Job | null> {
  return (await (await request('/api/editor')).json()) as Job | null
}

export async function startNewReel(): Promise<void> {
  await request('/api/editor/new', { method: 'POST' })
}

export async function getMusic(job: Job): Promise<File | null> {
  if (!job.music_name) return null
  const response = await request(`/api/jobs/${encodeURIComponent(job.id)}/music`)
  return new File([await response.arrayBuffer()], job.music_name, {
    type: response.headers.get('Content-Type') ?? 'audio/mpeg',
  })
}

export type InstagramAccount = components['schemas']['InstagramAccount']
export type PublishTarget = NonNullable<Job['publish_target']>

export async function getInstagramAccount(): Promise<InstagramAccount | null> {
  return (await (await request('/api/instagram')).json()) as InstagramAccount | null
}

export type InstagramPost = components['schemas']['InstagramPost']

export async function getInstagramPosts(): Promise<InstagramPost[]> {
  return (await (await request('/api/instagram/posts')).json()) as InstagramPost[]
}

export type SiteStats = components['schemas']['SiteStats']

export async function getSiteStats(): Promise<SiteStats | null> {
  return (await (await request('/api/analytics')).json()) as SiteStats | null
}

export function publishVideo(
  source: Job,
  target: PublishTarget,
  caption: string | null,
): Promise<Job> {
  const body = new FormData()
  body.append('target', target)
  if (caption) body.append('caption', caption)
  return requestJob(`/api/jobs/${encodeURIComponent(source.id)}/publish`, { method: 'POST', body })
}
