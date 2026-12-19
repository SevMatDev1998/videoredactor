import subprocess
import time
from pathlib import Path

import httpx
import modal

from app.brand import BrandStore
from app.config import Settings
from app.editor import EditorProject
from app.jobs import JobRunner, JobStore
from app.main import build_runner, create_app
from app.remote import JsonTable, ModalQueue, RemoteSpeaker, WatchedTable, retry
from app.schemas import Voice
from app.separation import RoformerSeparator
from app.tts import LocalSpeaker
from app.uploads import MAX_AGE_SECONDS, remove_older_than

HERE = Path(__file__).resolve().parent
DATA = Path("/data")
MODELS = Path("/models")
SITE_PACKAGES = "/usr/local/lib/python3.13/site-packages"
OLLAMA_URL = "http://localhost:11434"
OLLAMA_START_SECONDS = 60
NO_SESSION_KEY_MESSAGE = "VT_SESSION_KEY is missing from the videotranslator secret"
RELOAD_ERROR_MESSAGE = "Не удалось открыть файлы задачи на сервере, попробуй еще раз"
KOKORO_RELEASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
LAMA_URL = (
    "https://github.com/enesmsahin/simple-lama-inpainting/releases/download/v0.1.0/big-lama.pt"
)
FACE_MODEL_URL = (
    "https://github.com/opencv/opencv_zoo/raw/main/models/"
    "face_detection_yunet/face_detection_yunet_2023mar.onnx"
)
FACE_MODEL = "/opt/yunet/face_detection_yunet_2023mar.onnx"
CHATTERBOX_WARMUP = (
    "from chatterbox.tts_turbo import ChatterboxTurboTTS; "
    "ChatterboxTurboTTS.from_pretrained(device='cpu')"
)

ENVIRONMENT = {
    "PYTHONUNBUFFERED": "1",
    "HF_HOME": str(MODELS / "hf"),
    "OLLAMA_MODELS": str(MODELS / "ollama"),
    "LD_LIBRARY_PATH": f"{SITE_PACKAGES}/nvidia/cublas/lib:{SITE_PACKAGES}/nvidia/cudnn/lib",
    "VT_WORK_DIR": str(DATA / "work"),
    "VT_VOICE_CACHE_DIR": str(DATA / "voices"),
    "VT_TTS_MODEL": str(MODELS / "kokoro/kokoro-v1.0.onnx"),
    "VT_TTS_VOICES": str(MODELS / "kokoro/voices-v1.0.bin"),
    "VT_LAMA_MODEL": str(MODELS / "lama/big-lama.pt"),
    "VT_FACE_MODEL": FACE_MODEL,
    "VT_CHATTERBOX_PYTHON": "/opt/tts/bin/python",
    "VT_FRONTEND_DIST": "/root/static",
    "VT_TEXT_READERS": '["rapid"]',
    "VT_DIARIZATION_DEVICE": "cuda",
    "VT_DEVICE": "cuda",
    "VT_OLLAMA_URL": OLLAMA_URL,
    "VT_CORS_ORIGINS": "[]",
    "VT_CLEAR_WORK_DIR": "false",
    "VT_MAX_UPLOAD_MB": "500",
}

image = (
    modal.Image.debian_slim(python_version="3.13")
    .apt_install("ffmpeg", "fonts-dejavu-core", "curl", "ca-certificates", "zstd", "nodejs")
    .run_commands("curl -fsSL https://ollama.com/install.sh | sh")
    .pip_install_from_pyproject(str(HERE / "pyproject.toml"))
    .pip_install("nvidia-cublas-cu12", "nvidia-cudnn-cu12==9.*")
    .run_commands(
        "python -m venv /opt/tts",
        "/opt/tts/bin/pip install numpy cython 'setuptools<81' wheel",
        "/opt/tts/bin/pip install --no-build-isolation pkuseg",
        "/opt/tts/bin/pip install chatterbox-tts 'setuptools<81'",
    )
    .apt_install("unzip")
    .run_commands("curl -fsSL https://deno.land/install.sh | DENO_INSTALL=/usr/local sh -s -- -y")
    .run_commands(f"mkdir -p /opt/yunet && curl -fsSL -o {FACE_MODEL} {FACE_MODEL_URL}")
    .env(ENVIRONMENT)
    .add_local_dir(HERE / "app", "/root/app")
    .add_local_dir(HERE / "scripts", "/root/scripts")
    .add_local_dir(HERE.parent / "frontend/dist", "/root/static")
)

app = modal.App("videotranslator", image=image)
data = modal.Volume.from_name("videotranslator-data", create_if_missing=True)
models = modal.Volume.from_name("videotranslator-models", create_if_missing=True)
jobs = modal.Dict.from_name("videotranslator-jobs", create_if_missing=True)
calls = modal.Dict.from_name("videotranslator-calls", create_if_missing=True)
secret = modal.Secret.from_name("videotranslator")
instagram = modal.Secret.from_name("videotranslator-instagram")
analytics = modal.Secret.from_name("videotranslator-analytics")


def start_ollama() -> subprocess.Popen[bytes]:
    server = subprocess.Popen(["ollama", "serve"])
    deadline = time.monotonic() + OLLAMA_START_SECONDS
    while time.monotonic() < deadline:
        try:
            httpx.get(OLLAMA_URL, timeout=2)
            return server
        except httpx.HTTPError:
            time.sleep(1)
    server.kill()
    raise RuntimeError("Ollama did not start")


def crashed(call_id: str) -> bool:
    try:
        modal.FunctionCall.from_id(call_id).get(timeout=0)
    except TimeoutError:
        return False
    except Exception:
        return True
    return False


@app.cls(
    gpu="L4",
    max_containers=1,
    timeout=3600,
    scaledown_window=300,
    volumes={str(DATA): data, str(MODELS): models},
    secrets=[secret],
)
class JobProcessor:
    @modal.enter()
    def load(self) -> None:
        self.settings = Settings()
        self.settings.work_dir.mkdir(parents=True, exist_ok=True)
        self.ollama = start_ollama()
        self.store = JobStore(JsonTable(jobs, before_finish=data.commit))
        self.runner: JobRunner = build_runner(self.settings, self.store)

    @modal.method()
    def process_job(
        self, job_id: str, media: str | None, image: str | None, music: str | None
    ) -> None:
        try:
            data.reload()
        except RuntimeError:
            self.store.update(job_id, status="failed", error=RELOAD_ERROR_MESSAGE)
            return
        work_dir = self.settings.work_dir
        try:
            self.runner.run(
                job_id,
                work_dir / media if media else None,
                work_dir / image if image else None,
                work_dir / music if music else None,
            )
        finally:
            data.commit()


@app.function(
    gpu="L4",
    max_containers=1,
    timeout=600,
    scaledown_window=120,
    volumes={str(DATA): data, str(MODELS): models},
    secrets=[secret],
)
def render_voice_sample(text: str, voice: Voice, target: str) -> None:
    LocalSpeaker(Settings()).speak(text, voice, Path(target))
    data.commit()


@app.function(volumes={str(DATA): data}, secrets=[secret, instagram, analytics], timeout=900)
@modal.concurrent(max_inputs=50)
@modal.asgi_app()
def web() -> object:
    settings = Settings()
    if not settings.session_key.get_secret_value():
        raise RuntimeError(NO_SESSION_KEY_MESSAGE)
    store = JobStore(WatchedTable(JsonTable(jobs), calls, crashed))
    processor = JobProcessor()
    queue = ModalQueue(
        settings.work_dir, store, processor.process_job.spawn, data.commit, data.reload, calls
    )
    speaker = RemoteSpeaker(render_voice_sample.remote, data.reload)
    project = EditorProject(
        settings.work_dir, lambda: retry(data.reload), lambda: retry(data.commit)
    )
    brands = BrandStore(settings.work_dir, lambda: retry(data.reload), lambda: retry(data.commit))
    return create_app(
        settings, speaker=speaker, store=store, queue=queue, project=project, brands=brands
    )


@app.function(volumes={str(DATA): data}, schedule=modal.Cron("0 4 * * *"))
def remove_old_files() -> int:
    data.reload()
    work_dir = Settings().work_dir
    work_dir.mkdir(parents=True, exist_ok=True)
    project, brands = EditorProject(work_dir), BrandStore(work_dir)
    removed = remove_older_than(
        work_dir,
        MAX_AGE_SECONDS,
        time.time(),
        lambda path: project.owns(path) or brands.owns(path),
    )
    data.commit()
    return removed


def fetch(url: str, target: Path) -> None:
    if target.is_file():
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["curl", "-fL", "-o", str(target), url], check=True)


@app.function(volumes={str(MODELS): models}, secrets=[secret], timeout=3600)
def download_models() -> None:
    settings = Settings()
    fetch(f"{KOKORO_RELEASE}/kokoro-v1.0.onnx", settings.tts_model)
    fetch(f"{KOKORO_RELEASE}/voices-v1.0.bin", settings.tts_voices)
    fetch(LAMA_URL, settings.lama_model)
    ollama = start_ollama()
    try:
        subprocess.run(["ollama", "pull", settings.translation_model], check=True)
    finally:
        ollama.kill()
    from faster_whisper import download_model

    for name in (settings.model_default, settings.model_hy):
        download_model(name)
    from pyannote.audio import Pipeline

    Pipeline.from_pretrained(settings.diarization_model, token=settings.hf_token)
    RoformerSeparator().load()
    subprocess.run([str(settings.chatterbox_python), "-c", CHATTERBOX_WARMUP], check=True)
    models.commit()
