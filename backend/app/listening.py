from pydantic import BaseModel

from app.schemas import Span

Interval = tuple[float, float]
TOUCH_SECONDS = 0.01


class Heard(BaseModel):
    language: str | None = None
    spans: list[Interval] = []
    words: list[Span] = []


def gaps(spans: list[Interval], start: float, end: float) -> list[Interval]:
    missing: list[Interval] = []
    cursor = start
    for left, right in sorted(spans):
        if right <= cursor or left >= end:
            continue
        if left > cursor:
            missing.append((cursor, left))
        cursor = max(cursor, right)
    if cursor < end:
        missing.append((cursor, end))
    return missing


def _joined(spans: list[Interval]) -> list[Interval]:
    joined: list[Interval] = []
    for left, right in sorted(spans):
        if joined and left <= joined[-1][1] + TOUCH_SECONDS:
            joined[-1] = (joined[-1][0], max(joined[-1][1], right))
        else:
            joined.append((left, right))
    return joined


def heard(previous: Heard, span: Interval, words: list[Span], language: str) -> Heard:
    left, right = span
    fresh = [word for word in words if left <= word.start < right]
    return Heard(
        language=previous.language or language,
        spans=_joined([*previous.spans, span]),
        words=sorted([*previous.words, *fresh], key=lambda word: word.start),
    )
