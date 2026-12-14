from typing import Literal

from pydantic import BaseModel

Language = Literal["auto", "ru", "hy", "en"]
JobStatus = Literal["queued", "processing", "done", "failed"]
TargetLanguage = Literal["ru", "hy", "en"]
JobKind = Literal["transcript", "reel", "clip", "voiceover", "download", "scan", "cleanup", "edit"]
DownloadMode = Literal["video", "audio"]
CleanMode = Literal["fast", "quality", "best"]
TextReader = Literal["vision", "rapid"]
Voice = Literal[
    "kokoro-female",
    "kokoro-male",
    "chatterbox-female",
    "chatterbox-male",
]


class Span(BaseModel):
    start: float
    end: float
    text: str


class Segment(Span):
    speaker: int | None = None
    translation: str | None = None


class Area(BaseModel):
    x: float
    y: float
    w: float
    h: float
    start: float
    end: float


class Region(Area):
    kind: Literal["text", "logo"]
    text: str = ""
    parts: list[Area] = []


class Job(BaseModel):
    id: str
    kind: JobKind = "transcript"
    status: JobStatus
    progress: float
    language: Language
    diarize: bool
    translate_to: TargetLanguage | None
    detected_language: str | None
    text: str
    segments: list[Segment]
    error: str | None
    clip_start: float | None = None
    clip_end: float | None = None
    voice: Voice | None = None
    music_volume: float | None = None
    source_url: str | None = None
    download_mode: DownloadMode | None = None
    title: str | None = None
    regions: list[Region] = []
    clean: bool = False
    clean_mode: CleanMode = "quality"
    text_reader: TextReader = "vision"
