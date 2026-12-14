import type { TextReader } from './api/client'

export function pickReader(readers: TextReader[], chosen: TextReader | null) {
  return chosen && readers.includes(chosen) ? chosen : readers[0]
}
