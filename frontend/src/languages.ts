import type { Language, TargetLanguage } from './api/client'
import { ru } from './i18n/ru'

export const TRANSLATIONS: TargetLanguage[] = ['ru', 'hy', 'en']

export const LANGUAGES: Language[] = ['auto', ...TRANSLATIONS]

export const isNamedLanguage = (code: string): code is Language => code in ru.languages
