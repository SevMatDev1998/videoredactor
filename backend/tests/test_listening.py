import pytest

from app.listening import Heard, gaps, heard
from app.schemas import Span


@pytest.mark.parametrize(
    ("spans", "wanted", "missing"),
    [
        ([], (10.0, 20.0), [(10.0, 20.0)]),
        ([(12.0, 15.0)], (10.0, 20.0), [(10.0, 12.0), (15.0, 20.0)]),
        ([(0.0, 30.0)], (10.0, 20.0), []),
        ([(0.0, 12.0), (18.0, 40.0)], (10.0, 20.0), [(12.0, 18.0)]),
        ([(0.0, 10.0)], (10.0, 20.0), [(10.0, 20.0)]),
    ],
)
def test_gaps_are_the_parts_not_heard_yet(
    spans: list[tuple[float, float]],
    wanted: tuple[float, float],
    missing: list[tuple[float, float]],
) -> None:
    assert gaps(spans, *wanted) == missing


def word(start: float, text: str) -> Span:
    return Span(start=start, end=start + 0.4, text=text)


def test_heard_adds_a_piece_in_time_order() -> None:
    before = Heard(language="en", spans=[(10.0, 20.0)], words=[word(11, "middle")])

    after = heard(before, (0.0, 10.0), [word(2, "first"), word(10.5, "spill")], "en")

    assert after.spans == [(0.0, 20.0)]
    assert [w.text for w in after.words] == ["first", "middle"]
    assert after.language == "en"


def test_heard_keeps_separate_pieces_apart() -> None:
    after = heard(Heard(), (30.0, 40.0), [word(31, "later")], "ru")

    after = heard(after, (0.0, 5.0), [word(1, "early")], "ru")

    assert after.spans == [(0.0, 5.0), (30.0, 40.0)]
    assert [w.text for w in after.words] == ["early", "later"]
    assert after.language == "ru"


def test_heard_keeps_the_first_language() -> None:
    assert heard(Heard(language="en"), (0.0, 5.0), [], "de").language == "en"
