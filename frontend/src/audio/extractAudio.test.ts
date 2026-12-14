// @vitest-environment node
import { execFileSync } from 'node:child_process'
import { mkdtempSync, readFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { beforeAll, expect, test } from 'vitest'
import { extractAudio } from './extractAudio'

let dir = ''

function makeVideo(name: string, withAudio: boolean, seconds = 2): File {
  const path = join(dir, name)
  const video = ['-f', 'lavfi', '-i', `testsrc=size=64x64:rate=5:duration=${seconds}`]
  const audio = withAudio ? ['-f', 'lavfi', '-t', String(seconds), '-i', 'sine=frequency=440'] : []
  const codecs = ['-c:v', 'mpeg4', ...(withAudio ? ['-c:a', 'aac'] : [])]
  execFileSync('ffmpeg', [
    '-loglevel',
    'error',
    '-y',
    ...video,
    ...audio,
    ...codecs,
    '-shortest',
    path,
  ])
  return new File([readFileSync(path)], name)
}

beforeAll(() => {
  dir = mkdtempSync(join(tmpdir(), 'extract-audio-'))
})

test('extracts the audio track into an m4a file named after the video', async () => {
  const progress: number[] = []
  const audio = await extractAudio(makeVideo('IMG_1769.MOV', true), (p) => progress.push(p))

  expect(audio.name).toBe('IMG_1769.m4a')
  expect(audio.type).toBe('audio/mp4')
  expect(audio.size).toBeGreaterThan(0)
  expect(progress.at(-1)).toBe(1)

  const path = join(dir, 'out.m4a')
  execFileSync('sh', ['-c', `cat > ${path}`], { input: Buffer.from(await audio.arrayBuffer()) })
  const streams = execFileSync('ffprobe', [
    '-v',
    'error',
    '-show_entries',
    'stream=codec_type',
    '-of',
    'csv=p=0',
    path,
  ])
    .toString()
    .trim()
  expect(streams).toBe('audio')
})

test('rejects a video without sound', async () => {
  await expect(extractAudio(makeVideo('silent.mp4', false), () => {})).rejects.toThrow(
    'В этом видео нет звуковой дорожки',
  )
})

test('rejects a file that is not a video', async () => {
  const notVideo = new File(['hello'], 'notes.mp4')
  await expect(extractAudio(notVideo, () => {})).rejects.toThrow(
    'Браузер не может прочитать этот файл. Попробуй mp4 или mov',
  )
})

async function durationOf(audio: File): Promise<number> {
  const path = join(dir, `${audio.name}-${audio.size}.m4a`)
  execFileSync('sh', ['-c', `cat > ${path}`], { input: Buffer.from(await audio.arrayBuffer()) })
  return Number(
    execFileSync('ffprobe', [
      '-v',
      'error',
      '-show_entries',
      'format=duration',
      '-of',
      'csv=p=0',
      path,
    ])
      .toString()
      .trim(),
  )
}

test('cuts only the requested piece of sound', async () => {
  const audio = await extractAudio(makeVideo('long.mp4', true, 6), () => {}, { start: 1.5, end: 4 })
  expect(await durationOf(audio)).toBeCloseTo(2.5, 1)
})

test('cuts from the start when only the end is given', async () => {
  const audio = await extractAudio(makeVideo('long2.mp4', true, 6), () => {}, { end: 2 })
  expect(await durationOf(audio)).toBeCloseTo(2, 1)
})
