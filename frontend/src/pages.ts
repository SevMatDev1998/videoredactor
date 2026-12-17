export type PageId =
  | 'editor'
  | 'transcribe'
  | 'audio'
  | 'reel'
  | 'clip'
  | 'voiceover'
  | 'youtube'
  | 'cleanup'
  | 'split'
  | 'instagram'
  | 'analytics'

export interface Page {
  id: PageId
  path: string
}

const toPage = (id: PageId): Page => ({ id, path: `/${id}` })

const TOOL_IDS: PageId[] = [
  'transcribe',
  'audio',
  'reel',
  'clip',
  'voiceover',
  'youtube',
  'cleanup',
  'split',
]

export const EDITOR = toPage('editor')
export const INSTAGRAM = toPage('instagram')
export const ANALYTICS = toPage('analytics')
export const TOOLS = TOOL_IDS.map(toPage)
export const PAGES: Page[] = [EDITOR, ...TOOLS, INSTAGRAM, ANALYTICS]
