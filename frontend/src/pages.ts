export type PageId =
  'transcribe' | 'audio' | 'reel' | 'clip' | 'voiceover' | 'youtube' | 'cleanup' | 'editor'

export interface Page {
  id: PageId
  path: string
}

const PAGE_IDS: PageId[] = [
  'transcribe',
  'audio',
  'reel',
  'clip',
  'voiceover',
  'youtube',
  'cleanup',
  'editor',
]

export const PAGES: Page[] = PAGE_IDS.map((id) => ({ id, path: `/${id}` }))
