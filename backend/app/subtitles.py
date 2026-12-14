from app.schemas import Segment


def format_timestamp(seconds: float) -> str:
    total_ms = round(seconds * 1000)
    hours, rest = divmod(total_ms, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    secs, ms = divmod(rest, 1000)
    return f"{hours:02}:{minutes:02}:{secs:02},{ms:03}"


def _line(segment: Segment, use_translation: bool) -> str:
    text = (
        segment.translation if use_translation and segment.translation else segment.text
    ).strip()
    return text if segment.speaker is None else f"Спикер {segment.speaker}: {text}"


def _srt_block(index: int, segment: Segment, use_translation: bool) -> str:
    timing = f"{format_timestamp(segment.start)} --> {format_timestamp(segment.end)}"
    return f"{index}\n{timing}\n{_line(segment, use_translation)}\n"


def to_srt(segments: list[Segment], use_translation: bool = False) -> str:
    return "\n".join(
        _srt_block(index, seg, use_translation) for index, seg in enumerate(segments, start=1)
    )


def to_txt(segments: list[Segment], use_translation: bool = False) -> str:
    return "".join(f"{_line(seg, use_translation)}\n" for seg in segments)
