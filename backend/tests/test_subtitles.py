from app.schemas import Segment
from app.subtitles import format_timestamp, to_srt, to_txt


def test_format_timestamp() -> None:
    assert format_timestamp(0) == "00:00:00,000"
    assert format_timestamp(3661.5) == "01:01:01,500"
    assert format_timestamp(59.9996) == "00:01:00,000"


def test_to_srt() -> None:
    segments = [
        Segment(start=0, end=1.5, text=" Привет "),
        Segment(start=2, end=3, text="Բարեւ"),
    ]
    assert to_srt(segments) == (
        "1\n00:00:00,000 --> 00:00:01,500\nПривет\n\n2\n00:00:02,000 --> 00:00:03,000\nԲարեւ\n"
    )


def test_to_txt() -> None:
    segments = [Segment(start=0, end=1, text=" a "), Segment(start=1, end=2, text="b")]
    assert to_txt(segments) == "a\nb\n"


def test_speaker_label_is_prefixed() -> None:
    segments = [
        Segment(start=0, end=1, text="Привет", speaker=1),
        Segment(start=1, end=2, text="Ողջույն", speaker=2),
    ]
    assert to_srt(segments) == (
        "1\n00:00:00,000 --> 00:00:01,000\nСпикер 1: Привет\n\n"
        "2\n00:00:01,000 --> 00:00:02,000\nСпикер 2: Ողջույն\n"
    )
    assert to_txt(segments) == "Спикер 1: Привет\nСпикер 2: Ողջույն\n"


def test_translation_is_used_when_requested() -> None:
    segments = [
        Segment(start=0, end=1, text="Привет", speaker=1, translation="Hello"),
        Segment(start=1, end=2, text="Пока"),
    ]
    assert to_txt(segments, use_translation=True) == "Спикер 1: Hello\nПока\n"
    assert "Спикер 1: Hello" in to_srt(segments, use_translation=True)
    assert to_txt(segments) == "Спикер 1: Привет\nПока\n"


def test_empty_segments_give_empty_output() -> None:
    assert to_srt([]) == ""
    assert to_txt([]) == ""
