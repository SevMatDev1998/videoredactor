import {
  ALL_FORMATS,
  BlobSource,
  BufferTarget,
  Conversion,
  Input,
  Mp4OutputFormat,
  Output,
} from 'mediabunny'
import type { TimeRange } from '../format'
import i18n from '../i18n'

function audioName(videoName: string): string {
  const base = videoName.replace(/\.[^.]+$/, '') || 'audio'
  return `${base}.m4a`
}

async function hasAudio(input: Input): Promise<boolean> {
  try {
    return (await input.getPrimaryAudioTrack()) !== null
  } catch {
    throw new Error(i18n.t('errors.unreadable'))
  }
}

export async function extractAudio(
  video: File,
  onProgress: (progress: number) => void,
  range: TimeRange = {},
): Promise<File> {
  const input = new Input({ source: new BlobSource(video), formats: ALL_FORMATS })
  try {
    return await convert(input, video.name, onProgress, range)
  } finally {
    input.dispose()
  }
}

async function convert(
  input: Input,
  videoName: string,
  onProgress: (progress: number) => void,
  range: TimeRange,
): Promise<File> {
  if (!(await hasAudio(input))) throw new Error(i18n.t('errors.noAudio'))

  const target = new BufferTarget()
  const output = new Output({ format: new Mp4OutputFormat({ fastStart: 'in-memory' }), target })
  const conversion = await Conversion.init({
    input,
    output,
    video: { discard: true },
    trim: range,
    showWarnings: false,
  })
  if (!conversion.isValid) throw new Error(i18n.t('errors.cannotExtract'))

  conversion.onProgress = onProgress
  await conversion.execute()
  onProgress(1)
  if (!target.buffer) throw new Error(i18n.t('errors.cannotExtract'))
  return new File([target.buffer], audioName(videoName), { type: 'audio/mp4' })
}
