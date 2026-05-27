from __future__ import annotations

import io
import os
import time

os.environ["APP_DB_BACKEND"] = "sqlite"

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from backend.app import app


client = TestClient(app)


def make_photo(index: int) -> tuple[str, bytes, str]:
    image = Image.new("RGB", (900 + index * 10, 1200), (120 + index * 13, 170, 130 + index * 9))
    draw = ImageDraw.Draw(image)
    draw.rectangle((120, 180, 780, 1060), outline=(255, 255, 255), width=18)
    draw.ellipse((330, 280, 570, 520), fill=(255, 226, 205))
    draw.rectangle((270, 540, 630, 960), fill=(230, 100 + index * 10, 100))
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=90)
    return (f"photo-{index}.jpg", buffer.getvalue(), "image/jpeg")


def upload_count(count: int):
    files = [("files", make_photo(index)) for index in range(count)]
    return client.post("/api/photos/upload", files=files)


def wait_success(task_id: str):
    for _ in range(20):
        response = client.get(f"/api/tasks/{task_id}")
        body = response.json()
        if body["task"]["status"] == "success":
            return body
        time.sleep(0.1)
    raise AssertionError("task did not finish")


def test_full_hd_generation_flow_and_idempotent_charge():
    assert client.post("/api/dev/reset").json() == {"ok": True}

    too_few = upload_count(5)
    assert too_few.status_code == 400
    assert "至少上传 6 张照片" in too_few.json()["detail"]

    uploaded = upload_count(6)
    assert uploaded.status_code == 200
    task_id = uploaded.json()["task_id"]
    assert len(uploaded.json()["photos"]) == 6

    analyzed = client.post(f"/api/tasks/{task_id}/analyze")
    assert analyzed.status_code == 200
    analysis = analyzed.json()
    assert analysis["main_photo_id"]
    assert analysis["copy_text"]

    before = client.get("/api/user/profile").json()["user"]["token_balance"]
    generated = client.post(
        f"/api/tasks/{task_id}/generate",
        json={
            "plan": "hd",
            "scene": analysis["scene"],
            "mood": analysis["mood"],
            "copy_style": analysis["copy_style"],
            "location": analysis["location"],
            "copy_text": analysis["copy_text"],
            "template_id": analysis["template_id"],
        },
    )
    assert generated.status_code == 200
    assert generated.json()["tokens_charged"] == 200_000

    done = wait_success(task_id)
    assert done["task"]["status"] == "success"
    assert len(done["albums"]) == 1
    assert done["albums"][0]["has_watermark"] is False
    assert done["albums"][0]["image_url"].startswith("/media/results/")

    after = client.get("/api/user/profile").json()["user"]["token_balance"]
    assert after == before - 200_000

    duplicate = client.post(
        f"/api/tasks/{task_id}/generate",
        json={
            "plan": "hd",
            "scene": analysis["scene"],
            "mood": analysis["mood"],
            "copy_style": analysis["copy_style"],
            "location": analysis["location"],
            "copy_text": analysis["copy_text"],
            "template_id": analysis["template_id"],
        },
    )
    assert duplicate.status_code == 200
    assert duplicate.json()["already_charged"] is True
    assert client.get("/api/user/profile").json()["user"]["token_balance"] == after


def test_watermark_upgrade_charges_only_difference():
    assert client.post("/api/dev/reset").json() == {"ok": True}

    uploaded = upload_count(9).json()
    task_id = uploaded["task_id"]
    analysis = client.post(f"/api/tasks/{task_id}/analyze").json()
    generated = client.post(
        f"/api/tasks/{task_id}/generate",
        json={
            "plan": "watermark",
            "scene": analysis["scene"],
            "mood": analysis["mood"],
            "copy_style": analysis["copy_style"],
            "location": analysis["location"],
            "copy_text": analysis["copy_text"],
            "template_id": analysis["template_id"],
        },
    )
    assert generated.status_code == 200
    album = wait_success(task_id)["albums"][0]
    assert album["has_watermark"] is True
    assert client.get("/api/user/profile").json()["user"]["token_balance"] == 900_000

    upgraded = client.post(f"/api/albums/{album['album_id']}/upgrade")
    assert upgraded.status_code == 200
    assert upgraded.json()["album"]["has_watermark"] is False
    assert upgraded.json()["album"]["tokens_consumed"] == 200_000
    assert client.get("/api/user/profile").json()["user"]["token_balance"] == 800_000


def test_too_many_photos_are_rejected():
    assert client.post("/api/dev/reset").json() == {"ok": True}
    too_many = upload_count(13)
    assert too_many.status_code == 400
    assert "最多上传 12 张照片" in too_many.json()["detail"]
