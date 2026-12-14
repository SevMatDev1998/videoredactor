import re

LIMIT = 300
SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")
CLAUSE_END = re.compile(r"(?<=[,;:])\s+")


def _pack(parts: list[str], limit: int) -> list[str]:
    chunks: list[str] = []
    current = ""
    for part in parts:
        candidate = f"{current} {part}" if current else part
        if len(candidate) <= limit:
            current = candidate
            continue
        if current:
            chunks.append(current)
        current = part
    if current:
        chunks.append(current)
    return chunks


def _pieces(sentence: str, limit: int) -> list[str]:
    if len(sentence) <= limit:
        return [sentence]
    pieces: list[str] = []
    for clause in CLAUSE_END.split(sentence):
        pieces.extend(_pack(clause.split(), limit) if len(clause) > limit else [clause])
    return pieces


def split_text(text: str, limit: int = LIMIT) -> list[str]:
    sentences = [part for part in SENTENCE_END.split(" ".join(text.split())) if part]
    return _pack([piece for sentence in sentences for piece in _pieces(sentence, limit)], limit)
