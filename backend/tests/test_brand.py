import os
import subprocess
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.brand import BrandStore
from app.reels import HEIGHT, WIDTH, build_ass, render_clip
from app.schemas import Brand
from app.uploads import remove_older_than
from tests.conftest import RENDER_FFMPEG, MakeMedia, requires_libass
from tests.test_api import finish_download, wait_for_status
from tests.test_editor import Studio, finish_edit

RED = (255, 0, 0)
SETTINGS = {"name": "maxuplife", "place": "bottom-left", "size": "0.2", "opacity": "0.7"}


@pytest.fixture
def studio(tmp_path: Path, make_media: MakeMedia) -> Studio:
    return Studio(tmp_path, make_media("long.mp4", seconds=3))


def png(size: tuple[int, int], color: tuple[int, ...] = (*RED, 255)) -> bytes:
    content = BytesIO()
    Image.new("RGBA", size, color).save(content, "PNG")
    return content.getvalue()


def layer() -> bytes:
    content = BytesIO()
    picture = Image.new("RGBA", (WIDTH, HEIGHT))
    picture.paste((*RED, 255), (400, 200, 680, 400))
    picture.save(content, "PNG")
    return content.getvalue()


def frame(video: Path, second: float) -> Image.Image:
    shot = video.with_suffix(f".{second}.png")
    command = ["ffmpeg", "-v", "error", "-y", "-ss", str(second), "-i", str(video)]
    subprocess.run([*command, "-frames:v", "1", str(shot)], check=True)
    with Image.open(shot) as picture:
        return picture.convert("RGB")


def is_red(picture: Image.Image, place: tuple[int, int]) -> bool:
    pixel = picture.getpixel(place)
    assert isinstance(pixel, tuple)
    return pixel[0] > 200 and pixel[1] < 60 and pixel[2] < 60


def post_branded(client: TestClient, source: str) -> dict[str, Any]:
    response = client.post(
        "/api/edits",
        data={"source_job": source, "start": "0", "end": "2"},
        files={"brand": ("brand.png", layer(), "image/png")},
    )
    assert response.status_code == 202, response.text
    job = wait_for_status(client, response.json()["id"], {"done", "failed"})
    assert job["status"] == "done", job["error"]
    return job


@requires_libass
def test_render_clip_keeps_the_brand_on_screen_to_the_end(
    tmp_path: Path, make_media: MakeMedia
) -> None:
    media = make_media("long.mp4", seconds=3)
    subtitles = tmp_path / "words.ass"
    subtitles.write_text(build_ass([]), encoding="utf-8")
    brand = tmp_path / "brand.png"
    brand.write_bytes(layer())
    target = tmp_path / "clip.mp4"
    render_clip(media, 0, 2, subtitles, target, RENDER_FFMPEG, brand=brand)
    for second in (0, 1.7):
        picture = frame(target, second)
        assert is_red(picture, (540, 300))
        assert not is_red(picture, (540, 600))


def test_there_is_no_brand_until_it_is_saved(studio: Studio) -> None:
    with studio.open() as client:
        assert client.get("/api/brand").json() is None
        assert client.get("/api/brand/logo").status_code == 404


def test_the_brand_survives_a_restart_and_a_new_reel(studio: Studio) -> None:
    logo = png((40, 20))
    with studio.open() as client:
        files = {"logo": ("my logo.png", logo, "image/png")}
        saved = client.post("/api/brand", data=SETTINGS, files=files)
        assert saved.status_code == 200, saved.text
        assert client.post("/api/editor/new").status_code == 204
    with studio.open() as client:
        assert client.get("/api/brand").json() == {
            "name": "maxuplife",
            "place": "bottom-left",
            "size": 0.2,
            "opacity": 0.7,
            "logo_name": "my logo.png",
        }
        assert client.get("/api/brand/logo").content == logo


def test_saving_without_a_logo_removes_the_old_one(studio: Studio) -> None:
    with studio.open() as client:
        client.post("/api/brand", data=SETTINGS, files={"logo": ("logo.png", png((4, 4)))})
        client.post("/api/brand", data=SETTINGS)
        assert client.get("/api/brand").json()["logo_name"] is None
        assert client.get("/api/brand/logo").status_code == 404
    assert len(list((studio.work_dir / "brand").iterdir())) == 1


@pytest.mark.parametrize(
    "wrong", [{"size": "0.9"}, {"opacity": "2"}, {"place": "middle"}, {"name": "a" * 41}]
)
def test_refuses_settings_out_of_range(studio: Studio, wrong: dict[str, str]) -> None:
    with studio.open() as client:
        assert client.post("/api/brand", data=SETTINGS | wrong).status_code == 422


def test_refuses_a_logo_that_is_not_a_picture(studio: Studio) -> None:
    with studio.open() as client:
        response = client.post("/api/brand", data=SETTINGS, files={"logo": ("logo.txt", b"hi")})
        assert response.status_code == 415
        assert client.get("/api/brand").json() is None


@requires_libass
def test_a_reel_carries_the_brand(studio: Studio) -> None:
    with studio.open() as client:
        source = finish_download(client)["id"]
        plain = finish_edit(client, source)
        job = post_branded(client, source)
        assert not plain["branded"]
        assert job["branded"]
        assert not is_red(frame(studio.work_dir / f"{plain['id']}.mp4", 1), (540, 300))
        assert is_red(frame(studio.work_dir / f"{job['id']}.mp4", 1), (540, 300))
        assert len(studio.transcriber.calls) == 1
        assert client.post("/api/editor/new").status_code == 204
        assert not list(studio.work_dir.glob(f"{job['id']}*"))


def test_daily_cleanup_keeps_the_brand(tmp_path: Path) -> None:
    brands = BrandStore(tmp_path)
    brands.write(Brand(name="maxuplife"), None)
    os.utime(tmp_path / "brand", (0, 0))
    assert remove_older_than(tmp_path, 10, 1000, brands.owns) == 0
    assert brands.read() == Brand(name="maxuplife")


def test_saving_loads_fresh_files_first(tmp_path: Path) -> None:
    steps: list[str] = []
    brands = BrandStore(tmp_path, lambda: steps.append("load"), lambda: steps.append("save"))
    brands.write(Brand(name="maxuplife"), None)
    assert steps == ["load", "save"]
