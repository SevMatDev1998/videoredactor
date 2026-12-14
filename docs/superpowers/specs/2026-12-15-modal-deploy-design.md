# Deploy to Modal — design

## Intent

Videotranslator runs today only on the owner's Mac: one FastAPI process, an in-memory job store, a
single worker thread, files in `backend/data` that are wiped on every start, and two Mac-only
model (Apple Vision OCR). Orpheus voices were removed before this work; the voices are Kokoro and
Chatterbox, female and male. The owner wants the same site running in the cloud on
Modal, with heavy work going through Modal's built-in queue instead of our own thread and queue.

For now the only user is the owner. Scaling to more users is a later decision; nothing here should
block it, but nothing here is built for it either.

The Mac setup must keep working exactly as it does now. Modal is a second way to run the same code,
not a replacement.

## Goals

- One Modal app serves the built frontend and the API at a single public URL.
- Every job (transcript, reel, clip, edit, voiceover, download, scan, cleanup) runs in a GPU
  function started with `spawn`, so Modal queues it, starts a GPU when there is work and stops it
  when there is none.
- Job state and files survive restarts and redeploys.
- Apple Vision is off on the server (`VT_TEXT_READERS=["rapid"]`), as already designed.
- The API is closed: without a valid login nothing under `/api` works except `/api/health` and
  `/api/login`.

## Non-goals

- Several users, accounts, per-user data, billing.
- Running jobs in parallel. Jobs run one at a time, like today.
- Splitting work across different GPU types per job kind (approach 2 below). Possible later.
- Translating backend error messages.
- A CI deploy pipeline. Deploy is a manual `modal deploy` from the Mac.

## Anti-goals

- Breaking the local Mac flow (`uvicorn --reload` + Vite) or its tests.
- A GPU that bills while nobody uses the site.
- A public URL where anyone can start GPU jobs or read results.
- Secrets (HF token, password, signing key) in the repo or in the image.

## Constraints

- Python 3.13 backend, FastAPI, pydantic-settings with `VT_` prefix; React 19 + Vite frontend.
- Modal pricing (Dec 2026): L4 about $0.80/h, $30/month free credit, Volumes $0.09/GiB/month.
- Models and caches are about 20 GB: Whisper turbo and large-v3, pyannote, translategemma 12b in
  Ollama (about 8 GB, needs about 10 GB of GPU memory), Kokoro, LaMa, Chatterbox.
- Modal web endpoints are plain HTTP behind Modal's proxy; long requests and very large uploads are
  limited there, so the upload cap on Modal is set lower than locally (see "Left to the builder").
- Project rules: no code comments, Conventional Commits, no commits without the owner's approval,
  types searched before declared, lower layers never import from higher ones.

## Approaches

1. **One Modal app, one GPU function for every job kind (picked).** A CPU web function serves the
   frontend and API. Creating a job writes the input files to a Volume, saves the job in a
   `modal.Dict` and calls `process_job.spawn(...)`. `process_job` runs on an L4 with all models
   loaded once per container, Ollama started inside the same container. `max_containers=1` keeps
   jobs one at a time; Modal holds the rest in its queue. Pay only while the GPU works, plus 1-2
   minutes of cold start after idle.
2. **One GPU function per job kind.** Transcription on a T4, translation and voices on an L4, and
   so on. Slightly cheaper per job, but more code, more images and more cold starts. Too early for
   one user.
3. **The current server unchanged inside one GPU container.** Least work, but keeps our own queue
   (the owner asked for Modal's), loses jobs on restart, and bills the GPU for as long as the site
   is up.

The owner picked approach 1 ("delai kak pravilno schitaesh" after the recommendation).

## Decisions

### Code shape: the same pipeline, two ways to run it

`JobWorker` today mixes two things: the queue (thread + `queue.Queue`) and the pipeline
(`_process` and its helpers). Split them:

- **`JobRunner`** holds the pipeline: everything `JobWorker` has now except the thread and queue.
  Its entry point is `run(job_id, media, image, music)`, the body of today's `_process`. It also
  owns `output_path(job)`.
- **Local queue**: `JobWorker` keeps its thread and queue and calls `JobRunner.run`. Behaviour on
  the Mac does not change.
- **Modal queue**: a class whose `submit(...)` calls `process_job.spawn(job_id, media, image,
  music)` with paths relative to the work dir.

The API depends only on a small protocol for "submit a job" plus `output_path`, so `build_router`
gets either one without knowing which.

`JobStore` gets the same treatment: the current in-memory store stays for local runs; a
`DictJobStore` keeps `Job` objects (as JSON from `model_dump`) in a `modal.Dict` keyed by job id,
with the same `create`, `get`, `update` methods. The protocol both satisfy lives in `app/jobs.py`
next to `JobStore`.

### Modal app (`backend/modal_app.py`)

- **Image**: Debian slim, Python 3.13, ffmpeg, Node (for yt-dlp JS runtime), Ollama binary, the
  backend installed from `pyproject.toml`; the built `frontend/dist` copied in. A second Python
  environment inside the image for Chatterbox, like `.venv-tts` locally; its path is set through
  the existing `VT_CHATTERBOX_PYTHON` setting.
- **Volume `videotranslator-data`**, mounted at `/data`:
  - `/data/work` is `VT_WORK_DIR` (uploads, results);
  - `/data/models` holds Kokoro, LaMa, voice references;
  - `/data/hf` is `HF_HOME` (Whisper, pyannote, Chatterbox weights);
  - `/data/ollama` is `OLLAMA_MODELS`.
- **Dict `videotranslator-jobs`** for job state.
- **Secret `videotranslator`** with `VT_HF_TOKEN`, `VT_LOGIN`, `VT_PASSWORD`, `VT_SESSION_KEY`.
- **`web`**: `@modal.asgi_app()`, CPU only, builds the FastAPI app with `DictJobStore` and the Modal
  queue, serves `frontend/dist`. It loads no models.
- **`process_job`**: GPU `L4`, `max_containers=1`, timeout 1 hour, `scaledown_window` about 5
  minutes. `@modal.enter` starts `ollama serve`, builds the `JobRunner` with the real models.
  Before a job: `volume.reload()`. After a job (success or failure): `volume.commit()`.
- **`render_voice_sample`**: the "listen to voice" button currently runs TTS inside the web
  process. On Modal the web function calls this GPU function with `.remote()` and it writes the
  sample into the voice cache on the Volume; the web function then reloads the Volume and serves
  the file. Locally nothing changes.
- **`download_models`**: a one-off function run with `modal run` that fills the Volume (pulls the
  Ollama model, downloads Kokoro and LaMa files, warms the HF cache).

The web function calls `volume.commit()` after saving an upload and before `spawn`, and
`volume.reload()` before serving a result file.

On Modal the work dir is not wiped at start (it would delete other jobs' files). Instead an old-file
cleanup removes inputs and results older than 3 days; it runs as a daily `modal.Cron` function.

### Settings

New settings, all with local defaults that keep today's behaviour:

- `VT_SESSION_KEY: SecretStr`, the key that signs the login cookie;
- `VT_CLEAR_WORK_DIR: bool = True`, set to `false` on Modal.

On Modal: `VT_TEXT_READERS=["rapid"]`, `VT_DIARIZATION_DEVICE=cuda`, `VT_DEVICE=cuda`,
`VT_OLLAMA_URL=http://localhost:11434`, `VT_FRONTEND_DIST=/app/frontend`, `VT_CORS_ORIGINS=[]`.

### Login and API protection

- `POST /api/login` with the right pair sets an HttpOnly, `SameSite=Lax` cookie (`Secure` when the
  request came over https) holding a value signed with `VT_SESSION_KEY` (HMAC of the login, via the
  standard library). It still returns 204.
- `POST /api/logout` clears the cookie.
- A dependency on the API router rejects every request without a valid cookie with 401, except
  `/api/health` and `/api/login`.
- A cookie, not a header, because `<video src>` and download links cannot send headers. Locally the
  Vite proxy keeps frontend and API on one origin, so the cookie works there too.
- If `VT_LOGIN` is empty the API stays open, so local runs without a login keep working as today.
- Frontend: `request()` treats 401 as "logged out", clears `vt-logged-in` and shows the login page.
  The logout button calls `/api/logout`.

## Testing

- Unit tests for `DictJobStore` against a plain `dict` standing in for `modal.Dict` (same
  get/put interface), `JobRunner` through the existing worker tests, the Modal queue against a
  fake `spawn`, the cookie auth (no cookie, bad cookie, good cookie, open when no login set), and the
  settings defaults.
- `modal_app.py` itself is checked by deploying and running one job of each kind on Modal by hand;
  there is no automated test of real Modal.

## Left to the builder

- Exact image build steps and pinned versions for the Chatterbox environment.
- The upload cap on Modal (`VT_MAX_UPLOAD_MB`); start at 500 and adjust after trying a real upload
  through the Modal URL.
- How progress updates are throttled before writing to the Dict (every update is a network call).
- Whether `download_models` is one function or a few.
- README section on deploying: `modal setup`, creating the secret, `modal run` for models,
  `modal deploy`.

## What the owner has to do

- Create a Modal account and run `modal setup` on the Mac.
- Choose the login, password and session key for the Modal secret.
