# Deploy to Modal Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Run the same Videotranslator on Modal, with jobs going through Modal's queue (`spawn`) to one L4 GPU function, state in `modal.Dict`, files in a `modal.Volume`, and the API closed by a login cookie, while the Mac setup keeps working unchanged.

**Architecture:** `JobWorker` is split into `JobRunner` (the pipeline) and a queue. Locally the queue is today's thread; on Modal it is `ModalQueue`, which calls `process_job.spawn`. `JobStore` keeps its logic but stores jobs in any dict-like table, so a `modal.Dict` drops in. `backend/modal_app.py` wires a CPU web function and GPU functions around those pieces.

**Tech Stack:** Python 3.13, FastAPI, pydantic-settings, Modal SDK, React 19 + Vite, Vitest.

**Spec:** `docs/superpowers/specs/2026-12-15-modal-deploy-design.md`

## Global Constraints

- The Mac flow (`uvicorn app.main:app --reload` + Vite proxy) must behave exactly as today; all existing tests stay green.
- No code comments. Conventional Commits. No commit without the owner's explicit approval of the exact message; no AI attribution.
- Search for an existing type before declaring one; lower layers never import from higher ones.
- Modal: GPU `L4`, `max_containers=1`, job timeout 1 hour, `scaledown_window` 300 s.
- Volume `videotranslator-data` at `/data`: `/data/work`, `/data/models`, `/data/hf`, `/data/ollama`.
- Dict `videotranslator-jobs`. Secret `videotranslator` with `VT_HF_TOKEN`, `VT_LOGIN`, `VT_PASSWORD`, `VT_SESSION_KEY`.
- Modal env: `VT_TEXT_READERS=["rapid"]`, `VT_DIARIZATION_DEVICE=cuda`, `VT_DEVICE=cuda`, `VT_OLLAMA_URL=http://localhost:11434`, `VT_CORS_ORIGINS=[]`, `VT_CLEAR_WORK_DIR=false`, `VT_MAX_UPLOAD_MB=500`.
- Files older than 3 days are removed from the work dir on Modal, daily.
- If `VT_LOGIN` is empty the API stays open.
- Backend error messages stay in Russian, like the rest.

## Review Focus

1. A job finishes on the GPU but the web container serves a stale Volume view: result download must still find the file (reload before reading). Test in Task 2.
2. Progress callbacks fire hundreds of times per job; on Modal each write is a network call. Writes that change only `progress` by less than 0.01 are skipped, but status changes are never skipped. Test in Task 1.
3. The cookie must also open `<video src>` and download links, which send no headers. Test in Task 3 (`GET /api/jobs/{id}/video` with the cookie only).
4. A 401 on any request after the cookie expires must send the user back to the login page, not show a raw error. Test in Task 4.
5. Restarting the Modal web function must not delete other jobs' files (`VT_CLEAR_WORK_DIR=false`). Test in Task 2.

---

### Task 1: Split JobWorker into JobRunner and a queue; JobStore over any table

**Files:**
- Modify: `backend/app/jobs.py`
- Modify: `backend/app/main.py`, `backend/app/api.py` (types only)
- Test: `backend/tests/test_jobs.py`, `backend/tests/test_api.py`

**Interfaces:**
- Produces, in `app/jobs.py`:
  - `class JobTable(Protocol)`: `__getitem__(key: str) -> Job`, `__setitem__(key: str, value: Job) -> None`, `get(key: str) -> Job | None`. A plain `dict[str, Job]` and a `modal.Dict` both satisfy it.
  - `JobStore(table: JobTable | None = None)`; `create`, `get`, `update` unchanged in signature.
  - `def output_path(work_dir: Path, job: Job) -> Path` (module function; the old method's body).
  - `class JobRunner`: constructor takes exactly the arguments `JobWorker.__init__` takes today; `run(job_id: str, media: Path | None, image: Path | None, music: Path | None) -> None` is today's `_process`; `output_path(job) -> Path`.
  - `class JobQueue(Protocol)`: `submit(job_id: str, media: Path | None = None, image: Path | None = None, music: Path | None = None) -> None`, `output_path(job: Job) -> Path`.
  - `JobWorker(runner: JobRunner)`: `start`, `stop`, `submit`, `output_path`; thread and `queue.Queue` as today; `_discard` marks jobs failed through the runner's store.
- `build_router(settings, store: JobStore, queue: JobQueue, can_diarize: bool, speaker: Speaker)`.

- [ ] **Step 1: Write the failing tests** in `test_jobs.py`

```python
def test_store_keeps_jobs_in_given_table() -> None:
    table: dict[str, Job] = {}
    store = JobStore(table)
    job = store.create("en")
    assert table[job.id] == job
    store.update(job.id, status="processing")
    assert table[job.id].status == "processing"


def test_store_skips_tiny_progress_writes() -> None:
    table = CountingTable()
    store = JobStore(table)
    job = store.create("en")
    writes = table.writes
    for step in range(1, 100):
        store.update(job.id, progress=step / 1000)
    assert table.writes - writes <= 10
    store.update(job.id, status="done", progress=1.0)
    assert table[job.id].status == "done"
```

`CountingTable` is a test helper: a `dict[str, Job]` subclass counting `__setitem__` calls. Replace every `JobWorker(store, ...)` in tests with a helper `make_worker(store, ...) -> JobWorker` that returns `JobWorker(JobRunner(store, ...))`.

- [ ] **Step 2: Run, expect FAIL**

Run: `cd backend && .venv/bin/pytest -q tests/test_jobs.py`
Expected: FAIL, `JobStore()` takes no table / `JobRunner` not defined.

- [ ] **Step 3: Implement** the interfaces above. `JobStore.update` reads the current job, applies changes, and skips the write only when the sole changed key is `progress` and it moved by less than `PROGRESS_STEP = 0.01` from the last written value; the returned `Job` is the updated one either way. Keep the lock. `create_app` builds `JobRunner(...)` then `JobWorker(runner)`.

- [ ] **Step 4: Run whole suite**

Run: `cd backend && .venv/bin/pytest -q && .venv/bin/ruff check . && .venv/bin/mypy app`
Expected: all pass, no lint or type errors.

- [ ] **Step 5: Propose commit** `refactor(jobs): split job runner from local queue` and wait for approval.

### Task 2: Settings, injectable queue and speaker in create_app, ModalQueue, old-file cleanup

**Files:**
- Modify: `backend/app/config.py`, `backend/app/main.py`, `backend/app/uploads.py`
- Create: `backend/app/remote.py`
- Test: `backend/tests/test_api.py`, `backend/tests/test_remote.py`, `backend/tests/test_uploads.py` (create if missing)

**Interfaces:**
- Consumes: `JobQueue`, `JobStore`, `JobTable`, `output_path` from Task 1.
- Produces:
  - Settings: `session_key: SecretStr = SecretStr("")`, `clear_work_dir: bool = True`.
  - `create_app(settings=None, ..., store: JobStore | None = None, queue: JobQueue | None = None)`. When `queue` is given no runner or worker is built, no models are constructed, the lifespan starts nothing, and `can_diarize = bool(settings.hf_token)`. The lifespan calls `clear_dir(work_dir)` only when `settings.clear_work_dir`; otherwise it only creates the dir.
  - `app/uploads.py`: `def remove_older_than(path: Path, max_age_seconds: float, now: float) -> int` removes files and folders directly inside `path` whose mtime is older than `now - max_age_seconds`; returns how many were removed.
  - `app/remote.py`:
    - `class ModalQueue`: `__init__(self, work_dir: Path, spawn: Callable[[str, str | None, str | None, str | None], object], commit: Callable[[], None], reload: Callable[[], None])`. `submit` calls `commit()` then `spawn(job_id, media.name | None, image.name | None, music.name | None)`. `output_path(job)` calls `reload()` then returns `output_path(work_dir, job)`.
    - `class RemoteSpeaker`: `__init__(self, render: Callable[[str, Voice, str], None], reload: Callable[[], None])`; `speak(text, voice, target)` calls `render(text, voice, str(target))` then `reload()`. Satisfies `Speaker`.
  - `MAX_AGE_SECONDS = 3 * 24 * 3600` in `app/uploads.py`.

- [ ] **Step 1: Write the failing tests**

```python
def test_modal_queue_commits_then_spawns_file_names(tmp_path: Path) -> None:
    calls: list[object] = []
    queue = ModalQueue(tmp_path, lambda *a: calls.append(("spawn", a)), lambda: calls.append("commit"), lambda: calls.append("reload"))
    queue.submit("j1", tmp_path / "a.mp4", music=tmp_path / "m.mp3")
    assert calls == ["commit", ("spawn", ("j1", "a.mp4", None, "m.mp3"))]


def test_modal_queue_reloads_before_giving_output(tmp_path: Path) -> None:
    calls: list[str] = []
    queue = ModalQueue(tmp_path, lambda *a: None, lambda: None, lambda: calls.append("reload"))
    job = JobStore().create("auto", kind="download", download_mode="audio")
    assert queue.output_path(job) == tmp_path / f"{job.id}.m4a"
    assert calls == ["reload"]


def test_remote_speaker_renders_then_reloads(tmp_path: Path) -> None: ...
    # render called with (SAMPLE_TEXT, "kokoro-male", str(target)), then reload


def test_remove_older_than_keeps_fresh_files(tmp_path: Path) -> None: ...
    # old file + old folder (mtime set with os.utime to now-4 days) removed, fresh file kept, returns 2


def test_app_with_queue_hands_jobs_to_it(tmp_path: Path, make_media: MakeMedia) -> None: ...
    # create_app(settings, queue=FakeQueue(), store=JobStore()); POST /api/jobs -> 202,
    # FakeQueue.submitted == [(job_id, saved media path)], job status stays "queued"


def test_start_keeps_work_dir_when_clearing_is_off(tmp_path: Path) -> None: ...
    # file in work_dir survives entering TestClient with clear_work_dir=False
```

- [ ] **Step 2: Run, expect FAIL**

Run: `cd backend && .venv/bin/pytest -q tests/test_remote.py tests/test_uploads.py tests/test_api.py -k "queue or speaker or older or clearing"`
Expected: FAIL, `app.remote` missing.

- [ ] **Step 3: Implement** the interfaces above. `app/remote.py` imports nothing from Modal; it only takes callables.

- [ ] **Step 4: Run whole suite + lint + mypy** (command from Task 1). Expected: all pass.

- [ ] **Step 5: Propose commit** `feat(backend): run jobs through an injectable queue` and wait for approval.

### Task 3: Login cookie closes the API

**Files:**
- Create: `backend/app/auth.py`
- Modify: `backend/app/api.py` (login sets cookie, new logout), `backend/app/main.py` (middleware)
- Test: `backend/tests/test_api.py`

**Interfaces:**
- Produces, in `app/auth.py`:
  - `SESSION_COOKIE = "vt_session"`, `OPEN_PATHS = frozenset({"/api/health", "/api/login", "/api/logout"})`.
  - `def session_value(login: str, key: str) -> str`: `hmac.new(key.encode(), login.encode(), "sha256").hexdigest()`.
  - `def is_allowed(path: str, cookie: str | None, login: str, key: str) -> bool`: true when `login` is empty, when `path` does not start with `/api`, when `path` is in `OPEN_PATHS`, or when `cookie` matches `session_value` (compare with `hmac.compare_digest`).
- `create_app` resolves the key once: `settings.session_key` value, or `secrets.token_hex(32)` when empty.
- `POST /api/login` success: 204 and `Set-Cookie: vt_session=<value>; HttpOnly; SameSite=Lax; Path=/`, plus `Secure` when `request.url.scheme == "https"` or header `x-forwarded-proto` is `https`. Failure codes unchanged.
- `POST /api/logout`: 204, deletes the cookie.
- Rejected request: 401 JSON `{"detail": "Нужно войти"}`.

- [ ] **Step 1: Write the failing tests**

```python
def test_api_is_closed_without_cookie_when_login_set(tmp_path: Path) -> None:
    with make_client(tmp_path, FakeTranscriber([]), login="admin", password="pw") as client:
        assert client.get("/api/text-readers").status_code == 401
        assert client.get("/api/text-readers").json() == {"detail": "Нужно войти"}
        assert client.get("/api/health").status_code == 200


def test_login_cookie_opens_api_and_video_links(tmp_path: Path, make_media: MakeMedia) -> None: ...
    # login -> 204 with vt_session cookie HttpOnly; then POST /api/downloads with FakeDownloader,
    # wait done, GET /api/jobs/{id}/video -> 200 using only the cookie


def test_forged_cookie_is_rejected(tmp_path: Path) -> None: ...
    # client.cookies.set("vt_session", "x"); GET /api/text-readers -> 401


def test_logout_clears_cookie(tmp_path: Path) -> None: ...
    # login, logout -> 204, GET /api/text-readers -> 401


def test_api_stays_open_without_login(client: TestClient) -> None:
    assert client.get("/api/text-readers").status_code == 200
```

- [ ] **Step 2: Run, expect FAIL.** Run: `cd backend && .venv/bin/pytest -q tests/test_api.py -k "cookie or logout or closed or open_without"`. Expected: FAIL, 200 instead of 401.

- [ ] **Step 3: Implement** `app/auth.py`, the cookie in `log_in` (take `response: Response` and `request: Request`), `log_out`, and an HTTP middleware in `create_app` that returns the 401 when `is_allowed` is false. Existing login tests keep passing.

- [ ] **Step 4: Run whole suite + lint + mypy.** Expected: all pass.

- [ ] **Step 5: Propose commit** `feat(auth): protect the API with a login cookie` and wait for approval.

### Task 4: Frontend logs out on 401 and on the logout button

**Files:**
- Modify: `frontend/src/api/client.ts`, `frontend/src/App.tsx`
- Regenerate: `frontend/src/api/schema.d.ts` (`npm run gen:api`)
- Test: `frontend/src/App.test.tsx` (or the existing login test file)

**Interfaces:**
- Produces in `client.ts`: `export const LOGGED_OUT_EVENT = 'vt-logged-out'`; `request()` dispatches `window.dispatchEvent(new Event(LOGGED_OUT_EVENT))` on a 401 for any URL except `/api/login`, then throws as today; `export async function logOut(): Promise<void>` posts `/api/logout`.
- `App.tsx` listens for `LOGGED_OUT_EVENT`: removes `vt-logged-in`, shows the login page. The logout button awaits `logOut()` (ignoring its errors) and then does the same.

- [ ] **Step 1: Write the failing tests**

```tsx
test('goes back to login when the server says 401', async () => {
  localStorage.setItem('vt-logged-in', '1')
  stubFetch(jsonResponse({ detail: 'Нужно войти' }, 401))
  render(<App />)
  expect(await screen.findByLabelText('Логин')).toBeInTheDocument()
  expect(localStorage.getItem('vt-logged-in')).toBeNull()
})

test('logout tells the server', async () => { ... })
  // click 'Выйти' -> fetch called with '/api/logout' POST, login page shown
```

Use the label texts the login page already has.

- [ ] **Step 2: Run, expect FAIL.** Run: `cd frontend && npx vitest run src/App.test.tsx`.

- [ ] **Step 3: Implement** the interfaces above.

- [ ] **Step 4: Run** `cd frontend && npx vitest run && npx tsc -b && npx oxlint && npm run build`, then format with `npx prettier --no-config --single-quote --no-semi --print-width 100 --write src`. Expected: all pass.

- [ ] **Step 5: Propose commit** `feat(frontend): return to login when the session ends` and wait for approval.

### Task 5: Modal app

**Files:**
- Create: `backend/modal_app.py`
- Modify: `backend/pyproject.toml` (optional group `modal = ["modal>=1.3"]`; mypy override for `modal`), `backend/.env.example`, `README.md` (section "Деплой на Modal")
- Test: manual deploy (Task 6); `python -c "import modal_app"` must succeed locally.

**Interfaces:**
- Consumes: `create_app(store=..., queue=..., speaker=...)`, `JobStore(table)`, `JobRunner`, `ModalQueue`, `RemoteSpeaker`, `remove_older_than`, `MAX_AGE_SECONDS`, `LocalSpeaker`, `default_*` builders from `app/main.py`.
- Produces: Modal app `videotranslator` with functions `web`, `JobProcessor.process_job`, `JobProcessor.render_voice_sample`, `remove_old_files` (cron daily), `download_models`.

- [ ] **Step 1: Image.** `modal.Image.debian_slim(python_version="3.13")`, apt `ffmpeg fonts-dejavu-core curl ca-certificates zstd nodejs`, Ollama via `curl -fsSL https://ollama.com/install.sh | sh`, `pip_install_from_pyproject("pyproject.toml")`, Chatterbox venv at `/opt/tts` with the README commands, env `VT_CHATTERBOX_PYTHON=/opt/tts/bin/python`, `HF_HOME=/data/hf`, `OLLAMA_MODELS=/data/ollama`, `VT_WORK_DIR=/data/work`, `VT_TTS_MODEL=/data/models/kokoro/kokoro-v1.0.onnx`, `VT_TTS_VOICES=/data/models/kokoro/voices-v1.0.bin`, `VT_VOICE_CACHE_DIR=/data/models/voices`, `VT_LAMA_MODEL=/data/models/lama/big-lama.pt`, `VT_FRONTEND_DIST=/root/static`, plus the Modal env from Global Constraints. `LD_LIBRARY_PATH` must include the `nvidia/cublas/lib` and `nvidia/cudnn/lib` folders of site-packages so faster-whisper finds CUDA libraries. Then `add_local_dir("app", "/root/app")`, `add_local_dir("scripts", "/root/scripts")`, `add_local_dir("../frontend/dist", "/root/static")` (the deploy instructions build the frontend first).

- [ ] **Step 2: GPU class** `JobProcessor` with `gpu="L4"`, `max_containers=1`, `timeout=3600`, `scaledown_window=300`, the Volume, the Secret. `@modal.enter`: start `ollama serve` as a subprocess and wait until `http://localhost:11434` answers; build `JobRunner` with the real models from `app.main` builders and `JobStore(modal.Dict.from_name("videotranslator-jobs", create_if_missing=True))`. `process_job(job_id, media, image, music)`: `volume.reload()`, `runner.run` with names joined to the work dir, `volume.commit()` in `finally`. `render_voice_sample(text, voice, target)`: `LocalSpeaker(settings).speak(...)` then `volume.commit()`.

- [ ] **Step 3: Web function** with `@modal.asgi_app()`, CPU, the Volume and Secret, `min_containers=0`: `create_app(settings, store=JobStore(dict_), queue=ModalQueue(work_dir, process.spawn, volume.commit, volume.reload), speaker=RemoteSpeaker(render.remote, volume.reload))`.

- [ ] **Step 4: `remove_old_files`** with `schedule=modal.Cron("0 4 * * *")`: `volume.reload()`, `remove_older_than(work_dir, MAX_AGE_SECONDS, time.time())`, `volume.commit()`.

- [ ] **Step 5: `download_models`** (GPU not needed except Ollama pull works on CPU): downloads Kokoro files and LaMa file to `/data/models` using the README URLs, runs `ollama pull translategemma:12b` with a temporary `ollama serve`, warms the HF cache by loading Whisper `turbo` and `large-v3` and the pyannote pipeline once, commits the Volume.

- [ ] **Step 6: Check locally**

Run: `cd backend && .venv/bin/pip install -e ".[modal]" && .venv/bin/python -c "import modal_app" && .venv/bin/ruff check . && .venv/bin/mypy app modal_app.py && .venv/bin/pytest -q`
Expected: import ok, lint, types and tests pass.

- [ ] **Step 7: README "Деплой на Modal"**: `modal setup`, `modal secret create videotranslator VT_HF_TOKEN=... VT_LOGIN=... VT_PASSWORD=... VT_SESSION_KEY=$(openssl rand -hex 32)`, `cd frontend && npm run build`, `cd backend && modal run modal_app.py::download_models`, `modal deploy modal_app.py`. Add `VT_SESSION_KEY`, `VT_CLEAR_WORK_DIR` to `.env.example` and the settings table.

- [ ] **Step 8: Propose commit** `build(modal): add Modal deployment` and wait for approval.

### Task 6: First deploy and manual check (needs the owner's Modal account)

- [ ] **Step 1:** Owner runs `modal setup` on the Mac. Owner chooses login and password; create the secret as in the README.
- [ ] **Step 2:** `modal run modal_app.py::download_models`. Expected: Volume has `/data/models/kokoro`, `/data/models/lama`, `/data/ollama`, `/data/hf`.
- [ ] **Step 3:** `modal deploy modal_app.py`. Expected: a `https://...modal.run` URL.
- [ ] **Step 4:** In the browser: open the URL, log in, run one job of each kind (transcript with translation, reel, clip, edit with clean and voice, voiceover, download from a YouTube link, scan + cleanup), listen to each voice sample, reload the page during a job, download a result. Then `curl <url>/api/text-readers` without the cookie gives 401.
- [ ] **Step 5:** Note real cold start time and the cost shown in the Modal dashboard; report them to the owner. If the 500 MB upload cap fails through the Modal proxy, lower it and say so.
