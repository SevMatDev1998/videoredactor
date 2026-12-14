# Videotranslator: распознавание речи из видео. План реализации

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Локальный сервис: загрузка видео в браузере, распознавание речи локальной моделью Whisper (ru, hy, авто), прогресс, текст и `.srt`/`.txt`.

**Architecture:** FastAPI backend с очередью задач в памяти и одним фоновым воркером, который вызывает ffmpeg и `faster-whisper`. React + Vite + TS frontend опрашивает статус задачи. Типы frontend генерируются из OpenAPI схемы backend.

**Tech Stack:** Python 3.13, FastAPI, pydantic-settings, faster-whisper, ffmpeg, pytest, ruff, mypy; Node 24, React, Vite, TypeScript, openapi-typescript, Vitest, ESLint.

**Spec:** `docs/superpowers/specs/2026-12-12-video-transcription-design.md`

## Global Constraints

- Python строго 3.13 (`python3.13 -m venv backend/.venv`), не 3.14.
- Движок только `faster-whisper`. Никакого `mlx`, никаких внешних API.
- Модели по умолчанию: `turbo` для всего, кроме армянского; `large-v3` для `hy`. Обе задаются через env.
- Env префикс `VT_`. Лимит загрузки по умолчанию 2048 МБ.
- Языки API: `auto` | `ru` | `hy`. Статусы: `queued` | `processing` | `done` | `failed`.
- Расширения (регистр не важен): mp4, mov, mkv, webm, avi, mp3, wav, m4a.
- Один воркер, задачи строго по очереди.
- В коде нет комментариев. mypy strict, TypeScript strict.
- Типы frontend не пишутся вручную, только из сгенерированной схемы.
- Коммиты: Conventional Commits, без AI attribution. Перед каждым коммитом показать пользователю сообщение и ждать одобрения.

## Review Focus

- Файл `IMG_1769.MOV` с расширением в верхнем регистре должен приниматься (тест в Task 3).
- Видео без звуковой дорожки или битый файл: задача `failed` с понятным `error`, временные файлы удалены (тесты в Task 2 и Task 3).
- Видео с тишиной: задача `done` с пустым текстом, без выдуманных фраз (`vad_filter=True`, тест в Task 2, slow).
- Загрузка больше лимита: `413`, недописанный файл удален с диска (тест в Task 3).
- Опрос задачи после перезапуска backend получает `404`: frontend прекращает опрос и показывает ошибку, а не крутит прогресс вечно (тест в Task 5).

---

### Task 1: Каркас backend, настройки, схемы, субтитры

**Files:**
- Create: `.gitignore`, `backend/pyproject.toml`, `backend/app/__init__.py`, `backend/app/config.py`, `backend/app/schemas.py`, `backend/app/subtitles.py`
- Test: `backend/tests/test_subtitles.py`

**Interfaces:**
- Produces:
  - `Settings(BaseSettings)` с полями `model_default: str = "turbo"`, `model_hy: str = "large-v3"`, `device: Literal["auto","cpu","cuda"] = "auto"`, `compute_type: str = "default"`, `max_upload_mb: int = 2048`, `work_dir: Path = Path("data")`, `cors_origins: list[str] = ["http://localhost:5173"]`, `frontend_dist: Path | None = None`; `env_prefix="VT_"`, `env_file=".env"`. `get_settings() -> Settings` с `lru_cache`.
  - `Language = Literal["auto", "ru", "hy"]`, `JobStatus = Literal["queued", "processing", "done", "failed"]`
  - `Segment(BaseModel)`: `start: float`, `end: float`, `text: str`
  - `Job(BaseModel)`: `id: str`, `status: JobStatus`, `progress: float`, `language: Language`, `detected_language: str | None`, `text: str`, `segments: list[Segment]`, `error: str | None`
  - `format_timestamp(seconds: float) -> str`, `to_srt(segments: list[Segment]) -> str`, `to_txt(segments: list[Segment]) -> str`

- [ ] **Step 1: `git init`, `.gitignore`** (`.venv/`, `__pycache__/`, `data/`, `.env`, `node_modules/`, `dist/`, `.mypy_cache/`, `.pytest_cache/`, `.ruff_cache/`)
- [ ] **Step 2: `backend/pyproject.toml`**: зависимости `fastapi`, `uvicorn[standard]`, `python-multipart`, `pydantic-settings`, `faster-whisper`; extra `dev`: `pytest`, `httpx`, `ruff`, `mypy`. ruff: `select = ["E","F","I","B","UP","SIM","RUF"]`, `line-length = 100`. mypy: `strict = true`, `ignore_missing_imports` только для `faster_whisper`. pytest: маркер `slow`, `addopts = "-m 'not slow'"`.
- [ ] **Step 3: venv и установка**

Run: `cd backend && python3.13 -m venv .venv && .venv/bin/pip install -e ".[dev]"`
Expected: установка без ошибок.

- [ ] **Step 4: Failing tests `tests/test_subtitles.py`**

```python
def test_format_timestamp():
    assert format_timestamp(0) == "00:00:00,000"
    assert format_timestamp(3661.5) == "01:01:01,500"
    assert format_timestamp(59.9996) == "00:01:00,000"

def test_to_srt():
    segs = [Segment(start=0, end=1.5, text=" Привет "), Segment(start=2, end=3, text="Բարեւ")]
    assert to_srt(segs) == "1\n00:00:00,000 --> 00:00:01,500\nПривет\n\n2\n00:00:02,000 --> 00:00:03,000\nԲարեւ\n"

def test_to_txt():
    segs = [Segment(start=0, end=1, text=" a "), Segment(start=1, end=2, text="b")]
    assert to_txt(segs) == "a\nb\n"

def test_empty():
    assert to_srt([]) == "" and to_txt([]) == ""
```

- [ ] **Step 5: Run, FAIL** `cd backend && .venv/bin/pytest tests/test_subtitles.py -v`
- [ ] **Step 6: Implement** `config.py`, `schemas.py`, `subtitles.py`. `format_timestamp` округляет до миллисекунд целочисленно до разбиения на часы, минуты, секунды.
- [ ] **Step 7: Run, PASS** + `.venv/bin/ruff check . && .venv/bin/mypy app`
- [ ] **Step 8: Предложить коммит** `feat(backend): add settings, schemas and subtitle formatting`, ждать одобрения.

---

### Task 2: Извлечение аудио и распознавание

**Files:**
- Create: `backend/app/audio.py`, `backend/app/transcription.py`
- Test: `backend/tests/test_audio.py`, `backend/tests/test_transcription.py`, `backend/tests/conftest.py`

**Interfaces:**
- Consumes: `Settings`, `Language`, `Segment`
- Produces:
  - `class AudioExtractionError(Exception)`; `extract_audio(source: Path, target: Path) -> None` (ffmpeg, WAV 16 kHz mono, `-vn`, `-y`; при ненулевом коде поднимает `AudioExtractionError` с последней строкой stderr; `target` удаляется при ошибке)
  - `Transcript(BaseModel)`: `detected_language: str`, `segments: list[Segment]`
  - `ProgressCallback = Callable[[float], None]`
  - `class Transcriber(Protocol)`: `def transcribe(self, audio: Path, language: Language, on_progress: ProgressCallback) -> Transcript`
  - `pick_model(language: str, settings: Settings) -> str`
  - `class WhisperTranscriber`: `__init__(self, settings: Settings)`, реализует `Transcriber`, кеширует `WhisperModel` по имени под `threading.Lock`.
  - fixture `make_media(tmp_path) -> Callable[..., Path]` в `conftest.py`: генерирует через ffmpeg `lavfi` короткий файл (`sine` или `anullsrc`, опционально без аудио `testsrc`).

- [ ] **Step 1: Failing tests**

```python
def test_pick_model():
    s = Settings()
    assert pick_model("hy", s) == "large-v3"
    assert pick_model("ru", s) == "turbo"
    assert pick_model("en", s) == "turbo"

def test_extract_audio_ok(make_media, tmp_path):
    out = tmp_path / "a.wav"
    extract_audio(make_media("v.mp4", audio=True), out)
    assert out.stat().st_size > 0

def test_extract_audio_no_audio_track(make_media, tmp_path):
    with pytest.raises(AudioExtractionError):
        extract_audio(make_media("v.mp4", audio=False), tmp_path / "a.wav")
    assert not (tmp_path / "a.wav").exists()

def test_extract_audio_corrupt(tmp_path):
    bad = tmp_path / "bad.mp4"; bad.write_bytes(b"not a video")
    with pytest.raises(AudioExtractionError):
        extract_audio(bad, tmp_path / "a.wav")

@pytest.mark.slow
def test_whisper_silence_gives_empty_text(make_media, tmp_path):
    out = tmp_path / "a.wav"
    extract_audio(make_media("s.mp4", audio=True, silent=True), out)
    progress: list[float] = []
    t = WhisperTranscriber(Settings()).transcribe(out, "ru", progress.append)
    assert t.segments == [] and progress[-1] == 1.0
```

- [ ] **Step 2: Run, FAIL** `.venv/bin/pytest tests/test_audio.py tests/test_transcription.py -v`
- [ ] **Step 3: Implement `audio.py`** через `subprocess.run([...], capture_output=True)`, `-map 0:a:0` чтобы отсутствие дорожки давало ошибку.
- [ ] **Step 4: Implement `transcription.py`.** `device="auto"` и `compute_type` передаются в `WhisperModel` как есть. Алгоритм `transcribe`:
  - `auto`: `segments, info = model(settings.model_default).transcribe(audio, language=None, vad_filter=True)`; если `pick_model(info.language) != settings.model_default`, генератор отбрасывается и вызов повторяется моделью `pick_model(info.language)` с `language=info.language`.
  - `ru` / `hy`: сразу модель `pick_model(language)` с этим языком.
  - Итерация сегментов: `on_progress(min(seg.end / info.duration, 1.0))` если `duration > 0`; в конце `on_progress(1.0)`. Текст сегмента `strip()`, пустые сегменты отбрасываются.
- [ ] **Step 5: Run, PASS.** Затем один раз slow: `.venv/bin/pytest -m slow -v` (скачает модель `turbo`, ~1.6 ГБ). Expected: PASS.
- [ ] **Step 6: ruff + mypy**, предложить коммит `feat(backend): add audio extraction and whisper transcription`.

---

### Task 3: Загрузка файлов, хранилище задач, воркер

**Files:**
- Create: `backend/app/uploads.py`, `backend/app/jobs.py`
- Modify: `backend/tests/conftest.py` (добавить `FakeTranscriber`)
- Test: `backend/tests/test_uploads.py`, `backend/tests/test_jobs.py`

**Interfaces:**
- Consumes: `Settings`, `Job`, `Language`, `Segment`, `Transcriber`, `Transcript`, `extract_audio`, `AudioExtractionError`
- Produces:
  - `ALLOWED_EXTENSIONS: frozenset[str]` (с точкой, нижний регистр)
  - `class UnsupportedFileType(Exception)`, `class FileTooLarge(Exception)`
  - `async def save_upload(file: UploadFile, dest_dir: Path, max_bytes: int) -> Path`: имя на диске `uuid4().hex + suffix.lower()`, чтение кусками по 1 МБ, при превышении файл удаляется и поднимается `FileTooLarge`.
  - `class JobStore`: `create(language: Language) -> Job`, `get(job_id: str) -> Job | None`, `update(job_id: str, **changes: object) -> Job` (через `model_copy(update=...)` под `Lock`)
  - `class JobWorker`: `__init__(self, store: JobStore, transcriber: Transcriber, work_dir: Path)`, `submit(job_id: str, media: Path) -> None`, `start() -> None`, `stop() -> None` (sentinel в очередь, `join`). Поток `daemon=True`.
  - `FakeTranscriber(segments: list[Segment], detected: str = "ru", error: Exception | None = None)` в conftest.

- [ ] **Step 1: Failing tests**

```python
async def test_save_upload_accepts_uppercase_ext(tmp_path):
    path = await save_upload(upload("IMG_1769.MOV", b"x" * 10), tmp_path, 100)
    assert path.suffix == ".mov" and path.read_bytes() == b"x" * 10

async def test_save_upload_rejects_ext(tmp_path):
    with pytest.raises(UnsupportedFileType):
        await save_upload(upload("doc.pdf", b"x"), tmp_path, 100)

async def test_save_upload_too_large_cleans_up(tmp_path):
    with pytest.raises(FileTooLarge):
        await save_upload(upload("a.mp4", b"x" * 101), tmp_path, 100)
    assert list(tmp_path.iterdir()) == []

def test_worker_done(make_media, tmp_path):
    store = JobStore(); job = store.create("auto")
    worker = JobWorker(store, FakeTranscriber([Segment(start=0, end=1, text="hi")]), tmp_path)
    worker.start(); worker.submit(job.id, make_media("v.mp4", audio=True)); worker.stop()
    done = store.get(job.id)
    assert done.status == "done" and done.text == "hi" and done.progress == 1.0
    assert done.detected_language == "ru"
    assert list(tmp_path.iterdir()) == []

def test_worker_failed_on_bad_media(tmp_path):
    bad = tmp_path / "bad.mp4"; bad.write_bytes(b"junk")
    store = JobStore(); job = store.create("ru")
    worker = JobWorker(store, FakeTranscriber([]), tmp_path)
    worker.start(); worker.submit(job.id, bad); worker.stop()
    failed = store.get(job.id)
    assert failed.status == "failed" and failed.error
    assert list(tmp_path.iterdir()) == []

def test_worker_failed_on_transcriber_error(make_media, tmp_path): ...
```

`upload(name, data)` хелпер в conftest: `UploadFile(filename=name, file=BytesIO(data))`.

- [ ] **Step 2: Run, FAIL**
- [ ] **Step 3: Implement.** Воркер: статус `processing`, `extract_audio` в `work_dir/<job_id>.wav`, `transcribe` с колбэком `store.update(id, progress=p)`, затем `done` с `segments`, `text = to_txt(...).strip()`, `detected_language`. Любое исключение дает `failed` и `error=str(exc)` (для `AudioExtractionError` текст "Не удалось извлечь звук из файла"). Медиа и wav удаляются в `finally`.
- [ ] **Step 4: Run, PASS**, ruff + mypy.
- [ ] **Step 5: Предложить коммит** `feat(backend): add upload handling and job queue worker`.

---

### Task 4: API и приложение

**Files:**
- Create: `backend/app/api.py`, `backend/app/main.py`, `backend/app/export_openapi.py`
- Test: `backend/tests/test_api.py`

**Interfaces:**
- Consumes: всё из Task 1-3
- Produces:
  - `create_app(settings: Settings | None = None, transcriber: Transcriber | None = None) -> FastAPI`. В `lifespan` создает `work_dir`, `JobStore`, `JobWorker` (по умолчанию `WhisperTranscriber(settings)`, модели грузятся лениво), стартует и останавливает воркер. Состояние в `app.state`. CORS из `settings.cors_origins`. Если `settings.frontend_dist` существует, монтирует его `StaticFiles(html=True)` на `/` после роутера.
  - `app = create_app()` в `main.py` для `uvicorn app.main:app`.
  - Роуты (`APIRouter(prefix="/api")`): `POST /jobs` (`file: UploadFile`, `language: Language = Form("auto")`, ответ `Job`, 202), `GET /jobs/{job_id}` (`Job`, 404), `GET /jobs/{job_id}/srt` и `/txt` (`PlainTextResponse` с `Content-Disposition: attachment; filename="<id>.srt"`, 404, 409 если не `done`), `GET /health` (`{"status": "ok"}`).
  - Ошибки загрузки: `UnsupportedFileType` -> 415, `FileTooLarge` -> 413.
  - `python -m app.export_openapi <path>` пишет `create_app().openapi()` в JSON файл.

- [ ] **Step 1: Failing tests** (через `TestClient(create_app(settings_tmp, FakeTranscriber(...)))` как context manager):

```python
def test_create_and_poll_until_done(client, make_media):
    r = client.post("/api/jobs", files={"file": ("IMG_1769.MOV", make_media("v.mp4", audio=True).read_bytes())}, data={"language": "hy"})
    assert r.status_code == 202 and r.json()["status"] == "queued" and r.json()["language"] == "hy"
    job = wait_for_status(client, r.json()["id"], {"done"})
    assert job["text"] == "hi"
    srt = client.get(f"/api/jobs/{job['id']}/srt")
    assert srt.status_code == 200 and "00:00:00,000 --> 00:00:01,000" in srt.text
    assert "attachment" in srt.headers["content-disposition"]

def test_unknown_job_404(client): assert client.get("/api/jobs/nope").status_code == 404
def test_srt_before_done_409(...)  # FakeTranscriber с threading.Event, который держит задачу в processing
def test_bad_extension_415(client): ...
def test_too_large_413(client_small_limit): ...
def test_bad_language_422(client): ...
def test_health(client): ...
```

- [ ] **Step 2: Run, FAIL**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run, PASS**, ruff + mypy.
- [ ] **Step 5: Ручная проверка** `cd backend && .venv/bin/uvicorn app.main:app --reload`, открыть `http://localhost:8000/docs`, загрузить `IMG_1769.MOV`. Expected: задача доходит до `done`, текст осмысленный.
- [ ] **Step 6: Предложить коммит** `feat(backend): add jobs REST API`.

---

### Task 5: Frontend

**Files:**
- Create: `frontend/` (шаблон `npm create vite@latest frontend -- --template react-ts`), `frontend/src/api/schema.d.ts` (генерируется), `frontend/src/api/client.ts`, `frontend/src/hooks/useJob.ts`, `frontend/src/components/UploadForm.tsx`, `frontend/src/components/JobProgress.tsx`, `frontend/src/components/TranscriptView.tsx`, `frontend/src/App.tsx`, `frontend/src/App.css`
- Modify: `frontend/vite.config.ts` (proxy `/api` -> `http://localhost:8000`, `test.environment = "jsdom"`), `frontend/package.json`
- Test: `frontend/src/hooks/useJob.test.ts`, `frontend/src/App.test.tsx`

**Interfaces:**
- Consumes: OpenAPI схема из Task 4.
- Produces:
  - script `gen:api`: `cd ../backend && .venv/bin/python -m app.export_openapi ../frontend/openapi.json && cd ../frontend && openapi-typescript openapi.json -o src/api/schema.d.ts`
  - `type Job = components["schemas"]["Job"]`, `type Language = Job["language"]`, `type Segment = Job["segments"][number]` в `client.ts`
  - `createJob(file: File, language: Language): Promise<Job>`, `getJob(id: string): Promise<Job>`, `downloadUrl(id: string, format: "srt" | "txt"): string`. Ошибки: `class ApiError extends Error { status: number }`, текст из `detail` ответа.
  - `useJob(id: string | null, intervalMs = 2000): { job: Job | null; error: string | null }`: опрос через `setTimeout`, остановка на `done`/`failed`, на ошибке и при размонтировании.

- [ ] **Step 1: Scaffold, установить** `openapi-typescript`, `vitest`, `jsdom`, `@testing-library/react`, `@testing-library/user-event`. `tsconfig` strict (у шаблона уже), ESLint из шаблона.
- [ ] **Step 2: `npm run gen:api`**, Expected: `src/api/schema.d.ts` содержит `Job` с `status: "queued" | "processing" | "done" | "failed"`.
- [ ] **Step 3: Failing tests** (`fetch` мокается через `vi.stubGlobal`, таймеры `vi.useFakeTimers`):

```ts
test("polls until done and stops", async () => { /* processing, processing, done -> 3 вызова, дальше вызовов нет */ });
test("stops polling and reports error on 404", async () => { /* error === "Задача не найдена. Возможно, сервер был перезапущен." */ });
test("App: upload -> progress -> transcript and download links", async () => { /* текст сегмента виден, ссылки на /api/jobs/<id>/srt и /txt */ });
test("App: shows backend error on 415", async () => { /* detail из ответа виден пользователю */ });
```

- [ ] **Step 4: Run, FAIL** `cd frontend && npx vitest run`
- [ ] **Step 5: Implement.** UI как в макете спека: drag-and-drop и `input[type=file]` с `accept` из расширений спека, `select` языка (Авто, Русский, Армянский), кнопка заблокирована без файла и во время обработки, `progress` с процентом, сегменты с таймкодом `HH:MM:SS`, ссылки скачивания с атрибутом `download`, кнопка "Новый файл" сбрасывает состояние. Тексты интерфейса на русском.
- [ ] **Step 6: Run, PASS**, `npm run lint && npx tsc -b`
- [ ] **Step 7: Ручная проверка** backend + `npm run dev`, загрузить `IMG_1769.MOV` в `http://localhost:5173`. Expected: прогресс растет, текст появляется, `.srt` скачивается.
- [ ] **Step 8: Предложить коммит** `feat(frontend): add upload and transcript UI`.

---

### Task 6: README, Dockerfile

**Files:**
- Create: `README.md`, `backend/.env.example`, `Dockerfile`, `docker-compose.yml`, `.dockerignore`

**Interfaces:**
- Consumes: `create_app`, `VT_FRONTEND_DIST`

- [ ] **Step 1: README**: требования (Python 3.13, Node, ffmpeg), локальный запуск backend и frontend, тесты (`pytest`, `pytest -m slow`, `vitest`), `gen:api`, все `VT_` переменные, заметка что первая обработка скачивает модели (`turbo` ~1.6 ГБ, `large-v3` ~3 ГБ).
- [ ] **Step 2: Dockerfile** multi-stage: `node:24-slim` собирает frontend; `python:3.13-slim` + `apt-get install ffmpeg`, `pip install backend`, копирует `dist` в `/app/static`, `ENV VT_FRONTEND_DIST=/app/static VT_WORK_DIR=/data`, non-root пользователь, `CMD uvicorn app.main:app --host 0.0.0.0 --port 8000`. compose: порт 8000, volume для `/data` и для кеша моделей (`/home/app/.cache/huggingface`).
- [ ] **Step 3: Проверка** `docker compose build`. Expected: сборка без ошибок (локально запускать не обязательно).
- [ ] **Step 4: Предложить коммит** `docs: add README` и отдельно `build: add Dockerfile and compose`.
