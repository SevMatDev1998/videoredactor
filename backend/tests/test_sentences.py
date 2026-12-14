from scripts.sentences import split_text


def test_short_text_stays_whole() -> None:
    assert split_text("Stay positive. Keep going!") == ["Stay positive. Keep going!"]


def test_long_text_is_split_between_sentences() -> None:
    first = "Small steps every day lead to big changes in the long run."
    second = "Nobody sees the work you do when nobody is watching you."
    third = "But it shows up later, in every single result you get."
    assert split_text(f"{first} {second}  {third}", limit=130) == [
        f"{first} {second}",
        third,
    ]


def test_long_sentence_is_split_at_commas_then_words() -> None:
    text = "one two three four five six, seven eight nine ten eleven twelve thirteen fourteen"
    chunks = split_text(text, limit=30)
    assert chunks == [
        "one two three four five six,",
        "seven eight nine ten eleven",
        "twelve thirteen fourteen",
    ]
    assert " ".join(chunks) == text


def test_blank_text_gives_nothing() -> None:
    assert split_text("   \n ") == []
