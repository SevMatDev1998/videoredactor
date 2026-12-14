import json

import httpx
import pytest

from app.schemas import Segment
from app.translation import (
    OllamaTranslator,
    TranslationError,
    build_prompt,
    phrase_language,
    translate_segments,
)
from tests.conftest import FakeTranslator


def test_build_prompt_names_languages_and_ends_with_text() -> None:
    prompt = build_prompt("Привет", "ru", "hy")
    assert prompt.startswith("You are a professional Russian (ru) to Armenian (hy) translator.")
    assert "Produce only the Armenian translation" in prompt
    assert prompt.endswith("Please translate the following Russian text into Armenian:\n\n\nПривет")


def test_build_prompt_falls_back_to_code_for_unknown_language() -> None:
    assert build_prompt("x", "xx", "en").startswith(
        "You are a professional xx (xx) to English (en) translator."
    )


def test_translate_segments_keeps_timing_and_speakers() -> None:
    segments = [
        Segment(start=0, end=1, text="Привет", speaker=1),
        Segment(start=1, end=2, text="Пока", speaker=2),
    ]
    progress: list[float] = []
    result = translate_segments(segments, "ru", "en", FakeTranslator(), progress.append)
    assert result == [
        Segment(start=0, end=1, text="Привет", speaker=1, translation="[ru>en] Привет"),
        Segment(start=1, end=2, text="Пока", speaker=2, translation="[ru>en] Пока"),
    ]
    assert progress == [0.5, 1.0]


def test_translate_segments_skips_same_language() -> None:
    translator = FakeTranslator()
    segments = [Segment(start=0, end=1, text="Hello")]
    assert translate_segments(segments, "en", "en", translator, lambda _: None) == segments
    assert translator.calls == 0


def test_mixed_language_video_translates_only_foreign_phrases() -> None:
    segments = [
        Segment(start=0, end=1, text="Привет, как дела?"),
        Segment(start=1, end=2, text="Hello, I am fine."),
        Segment(start=2, end=3, text="Բարեւ, ինչպես ես"),
    ]
    result = translate_segments(segments, "ru", "ru", FakeTranslator(), lambda _: None)
    assert [s.translation for s in result] == [
        None,
        "[en>ru] Hello, I am fine.",
        "[hy>ru] Բարեւ, ինչպես ես",
    ]


@pytest.mark.parametrize(
    ("text", "detected", "expected"),
    [
        ("Բարեւ ձեզ", "ru", "hy"),
        ("Привет", "hy", "ru"),
        ("Привіт", "uk", "uk"),
        ("Hello there", "hy", "en"),
        ("Bonjour", "fr", "fr"),
        ("123 ...", "hy", "hy"),
        ("Ok, давай начнем работу", "en", "ru"),
    ],
)
def test_phrase_language_follows_its_alphabet(text: str, detected: str, expected: str) -> None:
    assert phrase_language(text, detected) == expected


def ollama_client(handler: httpx.MockTransport) -> httpx.Client:
    return httpx.Client(base_url="http://ollama", transport=handler)


def test_ollama_translator_sends_prompt_and_returns_text() -> None:
    requests: list[dict[str, object]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        return httpx.Response(200, json={"message": {"content": "  Բարեւ \n"}})

    translator = OllamaTranslator("translategemma:12b", ollama_client(httpx.MockTransport(handle)))
    assert translator.translate("Привет", "ru", "hy") == "Բարեւ"
    [body] = requests
    assert body["model"] == "translategemma:12b"
    assert body["stream"] is False
    assert body["messages"] == [{"role": "user", "content": build_prompt("Привет", "ru", "hy")}]


def test_ollama_translator_reports_unreachable_server() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    translator = OllamaTranslator("m", ollama_client(httpx.MockTransport(handle)))
    with pytest.raises(TranslationError, match="Переводчик недоступен"):
        translator.translate("a", "ru", "en")


def test_ollama_translator_reports_missing_model() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": "model 'm' not found"})

    translator = OllamaTranslator("m", ollama_client(httpx.MockTransport(handle)))
    with pytest.raises(TranslationError, match="model 'm' not found"):
        translator.translate("a", "ru", "en")
