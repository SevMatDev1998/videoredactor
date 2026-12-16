import i18n from './i18n'

export function formatTime(seconds: number): string {
  const total = Math.floor(seconds)
  const parts = [Math.floor(total / 3600), Math.floor((total % 3600) / 60), total % 60]
  return parts.map((part) => String(part).padStart(2, '0')).join(':')
}

const CLOCK_PART = /^\d+(\.\d+)?$/

export function parseTime(text: string): number | null {
  const parts = text.trim().split(':')
  if (parts.length > 3 || !parts.every((part) => CLOCK_PART.test(part))) return null
  const numbers = parts.map(Number)
  if (numbers.slice(1).some((part) => part >= 60)) return null
  return numbers.reduce((total, part) => total * 60 + part, 0)
}

export function formatClock(seconds: number): string {
  const tenths = Math.round(seconds * 10) / 10
  const hours = Math.floor(tenths / 3600)
  const minutes = Math.floor((tenths % 3600) / 60)
  const rest = Math.round((tenths % 60) * 10) / 10
  const secs = `${rest < 10 ? '0' : ''}${rest}`
  return hours ? `${hours}:${String(minutes).padStart(2, '0')}:${secs}` : `${minutes}:${secs}`
}

export function exactClock(seconds: number): string {
  const clock = formatClock(seconds)
  return parseTime(clock) === seconds ? clock : String(seconds)
}

export interface TimeRange {
  start?: number
  end?: number
}

export interface RangeText {
  start: string
  end: string
}

export const EMPTY_RANGE: RangeText = { start: '', end: '' }

export function toRangeText(start?: number | null, end?: number | null): RangeText {
  return {
    start: start ? exactClock(start) : '',
    end: typeof end === 'number' ? exactClock(end) : '',
  }
}

function readTime(text: string): number | undefined | null {
  return text.trim() ? parseTime(text) : undefined
}

export function readRange(text: RangeText): { range: TimeRange | null; problem: string | null } {
  const start = readTime(text.start)
  const end = readTime(text.end)
  if (start === null || end === null) return { range: null, problem: i18n.t('errors.timeFormat') }
  if (start !== undefined && end !== undefined && end <= start) {
    return { range: null, problem: i18n.t('errors.timeOrder') }
  }
  return {
    range: { ...(start !== undefined && { start }), ...(end !== undefined && { end }) },
    problem: null,
  }
}
