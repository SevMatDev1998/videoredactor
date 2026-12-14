from typing import Protocol

import httpx

from app.schemas import Segment, TargetLanguage
from app.transcription import ProgressCallback

LANGUAGE_NAMES = {
    "ru": "Russian",
    "hy": "Armenian",
    "en": "English",
    "uk": "Ukrainian",
    "ka": "Georgian",
    "de": "German",
    "fr": "French",
    "es": "Spanish",
    "it": "Italian",
    "tr": "Turkish",
    "fa": "Persian",
    "ar": "Arabic",
}


SCRIPT_RANGES = {
    "armenian": ((0x0530, 0x058F), (0xFB13, 0xFB17)),
    "cyrillic": ((0x0400, 0x04FF),),
    "latin": ((0x0041, 0x005A), (0x0061, 0x007A), (0x00C0, 0x024F)),
}
SCRIPT_LANGUAGES = {
    "armenian": ("hy",),
    "cyrillic": ("ru", "uk", "be", "bg", "sr", "kk"),
    "latin": ("en", "de", "fr", "es", "it", "tr", "pl", "pt", "nl"),
}


def _script(char: str) -> str | None:
    code = ord(char)
    for script, ranges in SCRIPT_RANGES.items():
        if any(low <= code <= high for low, high in ranges):
            return script
    return None


def phrase_language(text: str, detected: str) -> str:
    counts: dict[str, int] = {}
    for char in text:
        if script := _script(char):
            counts[script] = counts.get(script, 0) + 1
    if not counts:
        return detected
    languages = SCRIPT_LANGUAGES[max(counts, key=lambda script: counts[script])]
    return detected if detected in languages else languages[0]


class TranslationError(Exception):
    pass


class Translator(Protocol):
    def translate(self, text: str, source: str, target: TargetLanguage) -> str: ...


def build_prompt(text: str, source: str, target: str) -> str:
    source_name = LANGUAGE_NAMES.get(source, source)
    target_name = LANGUAGE_NAMES.get(target, target)
    return (
        f"You are a professional {source_name} ({source}) to {target_name} ({target}) translator. "
        f"Your goal is to accurately convey the meaning and nuances of the original {source_name} "
        f"text while adhering to {target_name} grammar, vocabulary, and cultural sensitivities.\n"
        f"Produce only the {target_name} translation, without any additional explanations or "
        f"commentary. Please translate the following {source_name} text into {target_name}:"
        f"\n\n\n{text}"
    )


def translate_segments(
    segments: list[Segment],
    source: str,
    target: TargetLanguage,
    translator: Translator,
    on_progress: ProgressCallback,
) -> list[Segment]:
    translated: list[Segment] = []
    for index, segment in enumerate(segments, start=1):
        language = phrase_language(segment.text, source)
        if language != target:
            translation = translator.translate(segment.text, language, target)
            segment = segment.model_copy(update={"translation": translation})
        translated.append(segment)
        on_progress(index / len(segments))
    return translated


class OllamaTranslator:
    def __init__(self, model: str, client: httpx.Client) -> None:
        self._model = model
        self._client = client

    def translate(self, text: str, source: str, target: TargetLanguage) -> str:
        body = {
            "model": self._model,
            "messages": [{"role": "user", "content": build_prompt(text, source, target)}],
            "stream": False,
            "options": {"temperature": 0},
        }
        try:
            response = self._client.post("/api/chat", json=body)
        except httpx.TransportError as exc:
            raise TranslationError("Переводчик недоступен, проверь что Ollama запущена") from exc
        if response.is_error:
            raise TranslationError(response.json().get("error", response.text))
        content: str = response.json()["message"]["content"]
        return content.strip()
