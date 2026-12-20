from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

Language = Literal["auto", "ru", "hy", "en"]
JobStatus = Literal["queued", "processing", "done", "failed"]
TargetLanguage = Literal["ru", "hy", "en"]
JobKind = Literal[
    "transcript",
    "reel",
    "clip",
    "voiceover",
    "download",
    "scan",
    "cleanup",
    "edit",
    "publish",
    "split",
    "speech",
]
PublishTarget = Literal["reels", "stories"]
DownloadMode = Literal["video", "audio"]
Track = Literal["voice", "music"]
CleanMode = Literal["fast", "quality", "best"]
TextReader = Literal["vision", "rapid"]
Frame = Literal["fit", "fill", "face", "manual"]
HeadingPlace = Literal["bar", "top", "center"]
BarStyle = Literal["dark", "blur"]
OwnPlace = Literal["start", "end"]
HeadingSize = Literal["small", "medium", "large"]
HeadingColor = Literal["white", "yellow"]
BrandPlace = Literal["top-left", "top", "top-right", "bottom-left", "bottom", "bottom-right"]
BrandName = Annotated[str, Field(max_length=40)]
BrandSize = Annotated[float, Field(ge=0.08, le=0.25)]
BrandOpacity = Annotated[float, Field(ge=0.2, le=1)]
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


class Rect(BaseModel):
    x: float
    y: float
    w: float
    h: float


class Area(Rect):
    start: float
    end: float


class Region(Area):
    kind: Literal["text", "logo"]
    text: str = ""
    parts: list[Area] = []


class Heading(BaseModel):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    place: HeadingPlace = "top"
    size: HeadingSize = "medium"
    color: HeadingColor = "white"
    box: bool = True
    seconds: Annotated[float, Field(gt=0)] | None = None
    band: Annotated[int, Field(ge=0, le=800)] = 0
    bar: BarStyle = "dark"
    offset: Annotated[float, Field(ge=0, le=1)] | None = None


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
    publish_target: PublishTarget | None = None
    post_url: str | None = None
    source_job: str | None = None
    script: str = ""
    music_name: str | None = None
    music_start: float | None = None
    music_end: float | None = None
    branded: bool = False
    remove_music: bool = False
    captions: bool = False
    frame: Frame = "fit"
    zoom: float = 1.0
    crop: Rect | None = None
    best_height: int | None = None
    words: list[Span] = []
    heard: list[tuple[float, float]] = []
    heading: Heading | None = None
    own_video: str | None = None
    own_place: OwnPlace = "end"
    crossfade: bool = True
    own_start: float | None = None
    own_end: float | None = None


class Brand(BaseModel):
    name: BrandName = ""
    place: BrandPlace = "bottom"
    size: BrandSize = 0.15
    opacity: BrandOpacity = 0.9
    logo_name: str | None = None


class InstagramAccount(BaseModel):
    id: str
    username: str
    followers_count: int | None = None


class InstagramPost(BaseModel):
    id: str
    permalink: str
    timestamp: str
    caption: str = ""
    image_url: str | None = None
    likes: int | None = None
    comments: int | None = None


class SiteTotals(BaseModel):
    users: int
    sessions: int
    views: int


class SiteCount(BaseModel):
    name: str
    total: int


class SiteStats(BaseModel):
    site: str
    time_zone: str
    online: int
    today: SiteTotals
    week: SiteTotals
    previous_week: SiteTotals
    days: list[SiteCount]
    pages: list[SiteCount]
    sources: list[SiteCount]
    countries: list[SiteCount]
