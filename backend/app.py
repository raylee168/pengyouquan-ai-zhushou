from __future__ import annotations

import json
import math
import os
import secrets
import shutil
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import BackgroundTasks, FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps, ImageStat
import pymysql
from pymysql.cursors import DictCursor


ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
UPLOAD_DIR = DATA_DIR / "uploads"
RESULT_DIR = DATA_DIR / "results"
THUMB_DIR = DATA_DIR / "thumbs"
DB_PATH = DATA_DIR / "app.db"
DEMO_USER_ID = "demo-user"
MAX_UPLOAD_SIZE = 10 * 1024 * 1024
ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
DB_BACKEND = os.getenv("APP_DB_BACKEND") or ("mysql" if os.getenv("MYSQL_HOST") else "sqlite")
MYSQL_CONFIG = {
    "host": os.getenv("MYSQL_HOST", "127.0.0.1"),
    "port": int(os.getenv("MYSQL_PORT", "3306")),
    "user": os.getenv("MYSQL_USER", "root"),
    "password": os.getenv("MYSQL_PASSWORD", ""),
    "database": os.getenv("MYSQL_DATABASE", "ai_album"),
    "charset": "utf8mb4",
}

for directory in (DATA_DIR, UPLOAD_DIR, RESULT_DIR, THUMB_DIR):
    directory.mkdir(parents=True, exist_ok=True)

PLANS = {
    "watermark": {
        "id": "watermark",
        "name": "水印版",
        "tokens": 100_000,
        "description": "低清预览图，带轻水印，适合试效果和分享。",
    },
    "hd": {
        "id": "hd",
        "name": "高清版",
        "tokens": 200_000,
        "description": "高清无水印，适合朋友圈直接发布。",
        "recommended": True,
    },
    "creative_3": {
        "id": "creative_3",
        "name": "3张创意版",
        "tokens": 500_000,
        "description": "一次生成 3 个风格版本，可选择最满意的一张。",
    },
}

SCENE_LABELS = {
    "spring_outing": "春游",
    "kid_daily": "晒娃",
    "travel": "旅行",
    "birthday": "生日",
    "kindergarten": "幼儿园",
    "daily": "日常",
    "festival": "节日",
}

MOOD_LABELS = {
    "happy": "开心",
    "healing": "治愈",
    "relaxed": "松弛",
    "proud": "骄傲",
    "tired_but_ok": "有点累",
    "gentle": "温柔",
    "funny": "搞笑",
}

COPY_STYLE_LABELS = {
    "daily": "日常口语",
    "cultural": "有点文化",
    "funny": "搞笑段子",
    "low_energy": "轻微丧感",
    "rednote": "小红书感",
    "elegant": "高级简短",
}

COPY_BANK = {
    "daily": "今天收集到一枚小小春天。花很热闹，心情也很亮。",
    "cultural": "春风有信，花开有期。今日得闲，也得欢喜。",
    "funny": "本来只是出门拍几张，结果每一张都很会抢镜。",
    "low_energy": "生活偶尔很累，但今天有光、有风，也算值得继续营业。",
    "rednote": "春天的正确打开方式：阳光、照片和一点刚刚好的开心。",
    "elegant": "春天很好，你也很好。",
}

DB_LOCK = threading.RLock()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_urlsafe(12)}"


def ensure_mysql_database() -> None:
    if DB_BACKEND != "mysql":
        return
    conn = pymysql.connect(
        host=MYSQL_CONFIG["host"],
        port=MYSQL_CONFIG["port"],
        user=MYSQL_CONFIG["user"],
        password=MYSQL_CONFIG["password"],
        charset=MYSQL_CONFIG["charset"],
        autocommit=True,
    )
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                f"CREATE DATABASE IF NOT EXISTS `{MYSQL_CONFIG['database']}` "
                "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
            )
    finally:
        conn.close()


def db() -> sqlite3.Connection | pymysql.connections.Connection:
    if DB_BACKEND == "mysql":
        ensure_mysql_database()
        return pymysql.connect(
            host=MYSQL_CONFIG["host"],
            port=MYSQL_CONFIG["port"],
            user=MYSQL_CONFIG["user"],
            password=MYSQL_CONFIG["password"],
            database=MYSQL_CONFIG["database"],
            charset=MYSQL_CONFIG["charset"],
            cursorclass=DictCursor,
            autocommit=False,
        )
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def adapt_sql(sql: str) -> str:
    if DB_BACKEND == "mysql":
        return sql.replace("?", "%s")
    return sql


def c_execute(conn: sqlite3.Connection | pymysql.connections.Connection, sql: str, params: tuple[Any, ...] = None) -> Any:
    args = params or ()
    if DB_BACKEND == "mysql":
        cursor = conn.cursor()
        cursor.execute(adapt_sql(sql), args)
        return cursor
    return conn.execute(sql, args)


def c_fetchone(
    conn: sqlite3.Connection | pymysql.connections.Connection, sql: str, params: tuple[Any, ...] = None
) -> dict[str, Any] | sqlite3.Row | None:
    cursor = c_execute(conn, sql, params)
    try:
        return cursor.fetchone()
    finally:
        if DB_BACKEND == "mysql":
            cursor.close()


def c_fetchall(
    conn: sqlite3.Connection | pymysql.connections.Connection, sql: str, params: tuple[Any, ...] = None
) -> list[dict[str, Any] | sqlite3.Row]:
    cursor = c_execute(conn, sql, params)
    try:
        return list(cursor.fetchall())
    finally:
        if DB_BACKEND == "mysql":
            cursor.close()


def execute(sql: str, params: tuple[Any, ...] = ()) -> None:
    with DB_LOCK:
        conn = db()
        try:
            cursor = c_execute(conn, sql, params)
            if DB_BACKEND == "mysql":
                cursor.close()
            conn.commit()
        finally:
            conn.close()


def query_one(sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | sqlite3.Row | None:
    with DB_LOCK:
        conn = db()
        try:
            return c_fetchone(conn, sql, params)
        finally:
            conn.close()


def query_all(sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any] | sqlite3.Row]:
    with DB_LOCK:
        conn = db()
        try:
            return c_fetchall(conn, sql, params)
        finally:
            conn.close()


def row_to_dict(row: dict[str, Any] | sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    if isinstance(row, dict):
        return row
    return {key: row[key] for key in row.keys()}


def media_url(path: str | Path) -> str:
    rel = Path(path).resolve().relative_to(DATA_DIR.resolve()).as_posix()
    return f"/media/{rel}"


def init_db() -> None:
    with DB_LOCK:
        conn = db()
        try:
            schema = (
            """
            CREATE TABLE IF NOT EXISTS users (
                id VARCHAR(64) PRIMARY KEY,
                nickname VARCHAR(255),
                token_balance INTEGER NOT NULL,
                gift_token_balance INTEGER NOT NULL,
                paid_token_balance INTEGER NOT NULL,
                created_at VARCHAR(40) NOT NULL,
                updated_at VARCHAR(40) NOT NULL
            );

            CREATE TABLE IF NOT EXISTS token_transactions (
                id VARCHAR(64) PRIMARY KEY,
                user_id VARCHAR(64) NOT NULL,
                type VARCHAR(32) NOT NULL,
                amount INTEGER NOT NULL,
                balance_after INTEGER NOT NULL,
                related_task_id VARCHAR(64),
                description TEXT NOT NULL,
                created_at VARCHAR(40) NOT NULL
            );

            CREATE TABLE IF NOT EXISTS tasks (
                id VARCHAR(64) PRIMARY KEY,
                user_id VARCHAR(64) NOT NULL,
                status VARCHAR(32) NOT NULL,
                progress INTEGER NOT NULL,
                plan VARCHAR(32),
                tokens_required INTEGER NOT NULL DEFAULT 0,
                tokens_charged INTEGER NOT NULL DEFAULT 0,
                selected_scene VARCHAR(64),
                selected_mood VARCHAR(64),
                selected_copy_style VARCHAR(64),
                location VARCHAR(255),
                copy_text TEXT,
                title_text VARCHAR(255),
                main_photo_id VARCHAR(64),
                template_id VARCHAR(128),
                error_message TEXT,
                created_at VARCHAR(40) NOT NULL,
                updated_at VARCHAR(40) NOT NULL
            );

            CREATE TABLE IF NOT EXISTS photos (
                id VARCHAR(64) PRIMARY KEY,
                user_id VARCHAR(64) NOT NULL,
                task_id VARCHAR(64) NOT NULL,
                original_path TEXT NOT NULL,
                thumbnail_path TEXT NOT NULL,
                width INTEGER NOT NULL,
                height INTEGER NOT NULL,
                size INTEGER NOT NULL,
                analysis_json TEXT,
                created_at VARCHAR(40) NOT NULL
            );

            CREATE TABLE IF NOT EXISTS albums (
                id VARCHAR(64) PRIMARY KEY,
                user_id VARCHAR(64) NOT NULL,
                task_id VARCHAR(64) NOT NULL,
                title VARCHAR(255) NOT NULL,
                copy_text TEXT NOT NULL,
                image_path TEXT NOT NULL,
                thumbnail_path TEXT NOT NULL,
                plan VARCHAR(32) NOT NULL,
                tokens_consumed INTEGER NOT NULL,
                has_watermark INTEGER NOT NULL,
                can_redownload INTEGER NOT NULL,
                created_at VARCHAR(40) NOT NULL
            );
            """
            )
            if DB_BACKEND == "mysql":
                with conn.cursor() as cursor:
                    for statement in schema.split(";"):
                        if statement.strip():
                            cursor.execute(statement)
                    existing = c_fetchone(conn, "SELECT id FROM users WHERE id = ?", (DEMO_USER_ID,))
                    if existing is None:
                        ts = now_iso()
                        c_execute(
                            conn,
                            """
                            INSERT INTO users
                            (id, nickname, token_balance, gift_token_balance, paid_token_balance, created_at, updated_at)
                            VALUES (?, ?, ?, ?, ?, ?, ?)
                            """,
                            (DEMO_USER_ID, "体验用户", 1_000_000, 1_000_000, 0, ts, ts),
                        ).close()
                        c_execute(
                            conn,
                            """
                            INSERT INTO token_transactions
                            (id, user_id, type, amount, balance_after, related_task_id, description, created_at)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (new_id("tx"), DEMO_USER_ID, "gift", 1_000_000, 1_000_000, None, "新用户赠送 Token", ts),
                        ).close()
            else:
                conn.executescript(schema)
                existing = conn.execute("SELECT id FROM users WHERE id = ?", (DEMO_USER_ID,)).fetchone()
                if existing is None:
                    ts = now_iso()
                    conn.execute(
                        """
                        INSERT INTO users
                        (id, nickname, token_balance, gift_token_balance, paid_token_balance, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (DEMO_USER_ID, "体验用户", 1_000_000, 1_000_000, 0, ts, ts),
                    )
                    conn.execute(
                        """
                        INSERT INTO token_transactions
                        (id, user_id, type, amount, balance_after, related_task_id, description, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (new_id("tx"), DEMO_USER_ID, "gift", 1_000_000, 1_000_000, None, "新用户赠送 Token", ts),
                    )
            conn.commit()
        finally:
            conn.close()


app = FastAPI(title="AI 相册文案生成器")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:5173", "http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.mount("/media", StaticFiles(directory=DATA_DIR), name="media")
init_db()


def user_profile() -> dict[str, Any]:
    user = row_to_dict(query_one("SELECT * FROM users WHERE id = ?", (DEMO_USER_ID,)))
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")
    return {
        "id": user["id"],
        "nickname": user["nickname"],
        "token_balance": user["token_balance"],
        "gift_token_balance": user["gift_token_balance"],
        "paid_token_balance": user["paid_token_balance"],
    }


def load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        Path("C:/Windows/Fonts/msyhbd.ttc" if bold else "C:/Windows/Fonts/msyh.ttc"),
        Path("C:/Windows/Fonts/simhei.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    ]
    for candidate in candidates:
        if candidate.exists():
            return ImageFont.truetype(str(candidate), size=size)
    return ImageFont.load_default()


def crop_cover(img: Image.Image, size: tuple[int, int]) -> Image.Image:
    img = ImageOps.exif_transpose(img).convert("RGB")
    target_w, target_h = size
    ratio = max(target_w / img.width, target_h / img.height)
    resized = img.resize((math.ceil(img.width * ratio), math.ceil(img.height * ratio)), Image.Resampling.LANCZOS)
    left = (resized.width - target_w) // 2
    top = (resized.height - target_h) // 2
    return resized.crop((left, top, left + target_w, top + target_h))


def rounded_paste(canvas: Image.Image, img: Image.Image, box: tuple[int, int, int, int], radius: int = 26) -> None:
    x, y, w, h = box
    crop = crop_cover(img, (w, h))
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w, h), radius=radius, fill=255)
    canvas.paste(crop, (x, y), mask)


def image_stats(path: Path) -> dict[str, Any]:
    with Image.open(path) as raw:
        img = ImageOps.exif_transpose(raw).convert("RGB")
        width, height = img.size
        small = img.resize((1, 1), Image.Resampling.BOX)
        r, g, b = small.getpixel((0, 0))
        gray = img.convert("L").resize((256, 256))
        brightness = ImageStat.Stat(gray).mean[0] / 255
        edges = gray.filter(ImageFilter.FIND_EDGES)
        sharpness = min(1.0, ImageStat.Stat(edges).stddev[0] / 45)
        has_person = height >= width or brightness > 0.35
        face_score = round((0.35 + sharpness * 0.4 + min(width, height) / max(width, height) * 0.25), 2)
        score = round(sharpness * 0.45 + brightness * 0.3 + (height / max(width, height)) * 0.25, 3)
        color_hex = f"#{r:02X}{g:02X}{b:02X}"
        scene_tags = ["daily"]
        if g > r and g > b:
            scene_tags = ["spring", "outdoor"]
        elif b > r and b > g:
            scene_tags = ["travel", "sky"]
        return {
            "width": width,
            "height": height,
            "has_person": has_person,
            "face_score": min(1.0, face_score),
            "sharpness_score": round(sharpness, 2),
            "brightness_score": round(brightness, 2),
            "is_main_candidate": score > 0.45,
            "scene_tags": scene_tags,
            "dominant_colors": [color_hex],
            "main_score": score,
        }


def infer_options(analyses: list[dict[str, Any]]) -> dict[str, Any]:
    colors = [item["dominant_colors"][0] for item in analyses if item.get("dominant_colors")]
    tags = {tag for item in analyses for tag in item.get("scene_tags", [])}
    scene = "spring_outing" if "spring" in tags else "travel" if "travel" in tags else "daily"
    mood = "happy" if scene in {"spring_outing", "travel"} else "healing"
    copy_style = "daily"
    return {
        "scene": scene,
        "mood": mood,
        "copy_style": copy_style,
        "location": "添加地点",
        "template_id": "premium_grid_spring_001",
        "dominant_colors": colors[:3] or ["#F1A6B8", "#8FBA8F"],
        "keywords": [SCENE_LABELS[scene], MOOD_LABELS[mood], "照片", "生活"],
    }


def compose_copy(style: str, location: str | None = None) -> dict[str, str]:
    body = COPY_BANK.get(style, COPY_BANK["daily"])
    if location and location != "添加地点":
        body = f"{location}，{body}"
    title = "把今天装进相册里" if style != "elegant" else "今日留白"
    return {"title": title, "body": body}


def serialize_photo(row: sqlite3.Row) -> dict[str, Any]:
    analysis = json.loads(row["analysis_json"]) if row["analysis_json"] else None
    return {
        "photo_id": row["id"],
        "thumbnail_url": media_url(row["thumbnail_path"]),
        "original_url": media_url(row["original_path"]),
        "width": row["width"],
        "height": row["height"],
        "analysis": analysis,
    }


def serialize_album(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "album_id": row["id"],
        "task_id": row["task_id"],
        "title": row["title"],
        "copy_text": row["copy_text"],
        "image_url": media_url(row["image_path"]),
        "thumbnail_url": media_url(row["thumbnail_path"]),
        "plan": row["plan"],
        "tokens_consumed": row["tokens_consumed"],
        "has_watermark": bool(row["has_watermark"]),
        "can_redownload": bool(row["can_redownload"]),
        "created_at": row["created_at"],
    }


@app.get("/api/user/profile")
def get_profile() -> dict[str, Any]:
    return {"user": user_profile()}


@app.get("/api/system/health")
def health() -> dict[str, str]:
    return {"status": "ok", "database": DB_BACKEND}


@app.get("/api/plans")
def get_plans() -> dict[str, Any]:
    return {"plans": list(PLANS.values())}


@app.post("/api/photos/upload")
async def upload_photos(files: list[UploadFile] = File(...)) -> dict[str, Any]:
    if len(files) < 6:
        raise HTTPException(status_code=400, detail="至少上传 6 张照片")
    if len(files) > 12:
        raise HTTPException(status_code=400, detail="最多上传 12 张照片")

    task_id = new_id("task")
    ts = now_iso()
    execute(
        """
        INSERT INTO tasks
        (id, user_id, status, progress, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (task_id, DEMO_USER_ID, "pending", 0, ts, ts),
    )

    saved: list[dict[str, Any]] = []
    for upload in files:
        suffix = Path(upload.filename or "").suffix.lower()
        if suffix not in ALLOWED_EXTENSIONS:
            raise HTTPException(status_code=400, detail="只支持 jpg、jpeg、png、webp 图片")
        content = await upload.read()
        if len(content) > MAX_UPLOAD_SIZE:
            raise HTTPException(status_code=400, detail="单张图片不能超过 10MB")

        photo_id = new_id("photo")
        original_path = UPLOAD_DIR / f"{photo_id}{suffix}"
        thumb_path = THUMB_DIR / f"{photo_id}.jpg"
        with original_path.open("wb") as fh:
            fh.write(content)

        try:
            with Image.open(original_path) as raw:
                img = ImageOps.exif_transpose(raw).convert("RGB")
                width, height = img.size
                thumb = img.copy()
                thumb.thumbnail((420, 420), Image.Resampling.LANCZOS)
                thumb.save(thumb_path, "JPEG", quality=86)
        except Exception as exc:
            original_path.unlink(missing_ok=True)
            raise HTTPException(status_code=400, detail="图片文件无法读取") from exc

        execute(
            """
            INSERT INTO photos
            (id, user_id, task_id, original_path, thumbnail_path, width, height, size, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (photo_id, DEMO_USER_ID, task_id, str(original_path), str(thumb_path), width, height, len(content), ts),
        )
        saved.append(serialize_photo(query_one("SELECT * FROM photos WHERE id = ?", (photo_id,))))

    return {"task_id": task_id, "photos": saved}


@app.post("/api/tasks/{task_id}/analyze")
def analyze_task(task_id: str) -> dict[str, Any]:
    task = query_one("SELECT * FROM tasks WHERE id = ? AND user_id = ?", (task_id, DEMO_USER_ID))
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    photos = query_all("SELECT * FROM photos WHERE task_id = ? ORDER BY created_at", (task_id,))
    if len(photos) < 6:
        raise HTTPException(status_code=400, detail="至少上传 6 张照片")

    analyses: list[dict[str, Any]] = []
    main_photo_id = photos[0]["id"]
    main_score = -1.0
    for photo in photos:
        analysis = image_stats(Path(photo["original_path"]))
        analyses.append(analysis)
        execute("UPDATE photos SET analysis_json = ? WHERE id = ?", (json.dumps(analysis, ensure_ascii=False), photo["id"]))
        if analysis["main_score"] > main_score:
            main_score = analysis["main_score"]
            main_photo_id = photo["id"]

    options = infer_options(analyses)
    copy = compose_copy(options["copy_style"], options["location"])
    execute(
        """
        UPDATE tasks
        SET selected_scene = ?, selected_mood = ?, selected_copy_style = ?, location = ?,
            copy_text = ?, title_text = ?, main_photo_id = ?, template_id = ?, progress = ?, updated_at = ?
        WHERE id = ?
        """,
        (
            options["scene"],
            options["mood"],
            options["copy_style"],
            options["location"],
            copy["body"],
            copy["title"],
            main_photo_id,
            options["template_id"],
            25,
            now_iso(),
            task_id,
        ),
    )
    return {
        **options,
        "main_photo_id": main_photo_id,
        "title": copy["title"],
        "copy_text": copy["body"],
        "photos": [serialize_photo(row) for row in query_all("SELECT * FROM photos WHERE task_id = ?", (task_id,))],
        "labels": {"scenes": SCENE_LABELS, "moods": MOOD_LABELS, "copy_styles": COPY_STYLE_LABELS},
    }


@app.post("/api/tasks/{task_id}/copy/rewrite")
async def rewrite_copy(task_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    task = query_one("SELECT * FROM tasks WHERE id = ? AND user_id = ?", (task_id, DEMO_USER_ID))
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    style = payload.get("rewrite_style") or payload.get("copy_style") or "daily"
    location = payload.get("location") or task["location"]
    copy = compose_copy(style, location)
    execute(
        "UPDATE tasks SET selected_copy_style = ?, copy_text = ?, title_text = ?, updated_at = ? WHERE id = ?",
        (style, copy["body"], copy["title"], now_iso(), task_id),
    )
    return {"copy_text": copy["body"], "title": copy["title"], "style": style}


def debit_tokens(conn: sqlite3.Connection | pymysql.connections.Connection, task_id: str, plan: str, amount: int) -> int:
    user = c_fetchone(conn, "SELECT * FROM users WHERE id = ?", (DEMO_USER_ID,))
    if user["token_balance"] < amount:
        raise HTTPException(
            status_code=402,
            detail=f"当前余额 {user['token_balance']:,} Token，还差 {amount - user['token_balance']:,} Token",
        )
    gift_used = min(user["gift_token_balance"], amount)
    paid_used = amount - gift_used
    gift_after = user["gift_token_balance"] - gift_used
    paid_after = user["paid_token_balance"] - paid_used
    balance_after = user["token_balance"] - amount
    ts = now_iso()
    cursor = c_execute(
        conn,
        """
        UPDATE users
        SET token_balance = ?, gift_token_balance = ?, paid_token_balance = ?, updated_at = ?
        WHERE id = ?
        """,
        (balance_after, gift_after, paid_after, ts, DEMO_USER_ID),
    )
    if DB_BACKEND == "mysql":
        cursor.close()
    cursor = c_execute(
        conn,
        """
        INSERT INTO token_transactions
        (id, user_id, type, amount, balance_after, related_task_id, description, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (new_id("tx"), DEMO_USER_ID, "consume", -amount, balance_after, task_id, f"{PLANS[plan]['name']}相册生成", ts),
    )
    if DB_BACKEND == "mysql":
        cursor.close()
    return balance_after


def refund_tokens(task_id: str, amount: int, description: str) -> None:
    with DB_LOCK:
        conn = db()
        try:
            user = c_fetchone(conn, "SELECT * FROM users WHERE id = ?", (DEMO_USER_ID,))
            balance_after = user["token_balance"] + amount
            gift_after = user["gift_token_balance"] + amount
            ts = now_iso()
            for cursor in (
                c_execute(
                    conn,
                    "UPDATE users SET token_balance = ?, gift_token_balance = ?, updated_at = ? WHERE id = ?",
                    (balance_after, gift_after, ts, DEMO_USER_ID),
                ),
                c_execute(
                    conn,
                    """
                    INSERT INTO token_transactions
                    (id, user_id, type, amount, balance_after, related_task_id, description, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (new_id("tx"), DEMO_USER_ID, "refund", amount, balance_after, task_id, description, ts),
                ),
                c_execute(
                    conn,
                    "UPDATE tasks SET status = ?, progress = ?, tokens_charged = 0, error_message = ?, updated_at = ? WHERE id = ?",
                    ("refunded", 0, description, ts, task_id),
                ),
            ):
                if DB_BACKEND == "mysql":
                    cursor.close()
            conn.commit()
        finally:
            conn.close()


@app.post("/api/tasks/{task_id}/generate")
async def generate_task(task_id: str, payload: dict[str, Any], background_tasks: BackgroundTasks) -> dict[str, Any]:
    plan = payload.get("plan")
    if plan not in PLANS:
        raise HTTPException(status_code=400, detail="生成档位不存在")

    with DB_LOCK:
        conn = db()
        try:
            task = c_fetchone(conn, "SELECT * FROM tasks WHERE id = ? AND user_id = ?", (task_id, DEMO_USER_ID))
            if not task:
                raise HTTPException(status_code=404, detail="任务不存在")
            existing_albums = c_fetchall(conn, "SELECT * FROM albums WHERE task_id = ?", (task_id,))
            if task["tokens_charged"] > 0 or existing_albums:
                user_balance = c_fetchone(conn, "SELECT token_balance FROM users WHERE id = ?", (DEMO_USER_ID,))[
                    "token_balance"
                ]
                return {
                    "task_id": task_id,
                    "status": task["status"],
                    "tokens_charged": task["tokens_charged"],
                    "balance_after": user_balance,
                    "already_charged": True,
                }

            amount = PLANS[plan]["tokens"]
            balance_after = debit_tokens(conn, task_id, plan, amount)
            ts = now_iso()
            cursor = c_execute(
                conn,
                """
                UPDATE tasks
                SET status = ?, progress = ?, plan = ?, tokens_required = ?, tokens_charged = ?,
                    selected_scene = ?, selected_mood = ?, selected_copy_style = ?, location = ?,
                    copy_text = ?, template_id = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    "processing",
                    35,
                    plan,
                    amount,
                    amount,
                    payload.get("scene") or task["selected_scene"] or "daily",
                    payload.get("mood") or task["selected_mood"] or "happy",
                    payload.get("copy_style") or task["selected_copy_style"] or "daily",
                    payload.get("location") or task["location"] or "添加地点",
                    payload.get("copy_text") or task["copy_text"] or COPY_BANK["daily"],
                    payload.get("template_id") or task["template_id"] or "premium_grid_spring_001",
                    ts,
                    task_id,
                ),
            )
            if DB_BACKEND == "mysql":
                cursor.close()
            conn.commit()
        finally:
            conn.close()

    background_tasks.add_task(run_generation, task_id)
    return {"task_id": task_id, "status": "processing", "tokens_charged": PLANS[plan]["tokens"], "balance_after": balance_after}


def draw_centered(draw: ImageDraw.ImageDraw, box: tuple[int, int, int, int], text: str, font: ImageFont.ImageFont, fill: str) -> None:
    left, top, right, bottom = box
    bbox = draw.textbbox((0, 0), text, font=font)
    x = left + (right - left - (bbox[2] - bbox[0])) // 2
    y = top + (bottom - top - (bbox[3] - bbox[1])) // 2
    draw.text((x, y), text, font=font, fill=fill)


def compose_album(task: sqlite3.Row, photos: list[sqlite3.Row], variant: int = 0) -> tuple[Path, Path]:
    palette = [
        {"bg": "#FFFDF9", "title": "#45362F", "muted": "#8A786E", "accent": "#EBA7B1", "soft": "#F7E8DE"},
        {"bg": "#F8FBF7", "title": "#31443A", "muted": "#708171", "accent": "#8FBA8F", "soft": "#EAF2E6"},
        {"bg": "#FAFAFF", "title": "#34384C", "muted": "#7C829A", "accent": "#9FA8DA", "soft": "#ECEEFF"},
    ][variant % 3]
    canvas = Image.new("RGB", (1080, 1440), palette["bg"])
    draw = ImageDraw.Draw(canvas)
    title_font = load_font(50, bold=True)
    body_font = load_font(28)
    small_font = load_font(22)
    watermark_font = load_font(34, bold=True)

    draw.rounded_rectangle((60, 58, 1020, 430), radius=36, fill=palette["soft"])
    draw.text((86, 84), task["title_text"] or "把今天装进相册里", font=title_font, fill=palette["title"])
    draw.text((90, 158), "AI 已帮你排好照片和文案", font=small_font, fill=palette["muted"])
    draw.ellipse((846, 76, 940, 170), fill=palette["accent"])
    draw.ellipse((928, 116, 982, 170), fill="#F4C86A")

    main_photo_id = task["main_photo_id"] or photos[0]["id"]
    main = next((p for p in photos if p["id"] == main_photo_id), photos[0])
    with Image.open(main["original_path"]) as hero:
        rounded_paste(canvas, hero, (650, 178, 300, 300), radius=150)
    draw.rounded_rectangle((626, 154, 974, 502), radius=174, outline=palette["accent"], width=6)

    photo_paths = [Path(row["original_path"]) for row in photos]
    slots = []
    size = 288
    gap = 28
    start_x = 80
    start_y = 520
    for row in range(3):
        for col in range(3):
            slots.append((start_x + col * (size + gap), start_y + row * (size + gap), size, size))
    for idx, slot in enumerate(slots):
        path = photo_paths[idx % len(photo_paths)]
        with Image.open(path) as img:
            rounded_paste(canvas, img, slot, radius=22)

    copy_text = task["copy_text"] or COPY_BANK["daily"]
    footer_top = 1320
    draw.rounded_rectangle((80, footer_top - 38, 1000, 1400), radius=24, fill="#FFFFFF")
    draw.text((112, footer_top - 12), copy_text[:44], font=body_font, fill=palette["title"])

    if task["plan"] == "watermark":
        overlay = Image.new("RGBA", canvas.size, (255, 255, 255, 0))
        odraw = ImageDraw.Draw(overlay)
        odraw.text((316, 696), "春日相册 AI 试用水印", font=watermark_font, fill=(80, 80, 80, 72))
        canvas = Image.alpha_composite(canvas.convert("RGBA"), overlay).convert("RGB")

    image_path = RESULT_DIR / f"{task['id']}_{variant}.jpg"
    thumb_path = THUMB_DIR / f"{task['id']}_{variant}_album.jpg"
    canvas.save(image_path, "JPEG", quality=92)
    thumb = canvas.copy()
    thumb.thumbnail((360, 480), Image.Resampling.LANCZOS)
    thumb.save(thumb_path, "JPEG", quality=86)
    return image_path, thumb_path


def run_generation(task_id: str) -> None:
    try:
        time.sleep(0.2)
        execute("UPDATE tasks SET progress = ?, updated_at = ? WHERE id = ?", (55, now_iso(), task_id))
        task = query_one("SELECT * FROM tasks WHERE id = ?", (task_id,))
        if not task:
            return
        photos = query_all("SELECT * FROM photos WHERE task_id = ? ORDER BY created_at", (task_id,))
        if not photos:
            raise RuntimeError("没有可用照片")
        execute("UPDATE tasks SET progress = ?, updated_at = ? WHERE id = ?", (75, now_iso(), task_id))
        count = 3 if task["plan"] == "creative_3" else 1
        for variant in range(count):
            image_path, thumb_path = compose_album(task, photos, variant)
            album_id = new_id("album")
            execute(
                """
                INSERT INTO albums
                (id, user_id, task_id, title, copy_text, image_path, thumbnail_path, plan,
                 tokens_consumed, has_watermark, can_redownload, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    album_id,
                    DEMO_USER_ID,
                    task_id,
                    task["title_text"] or "春日相册",
                    task["copy_text"] or COPY_BANK["daily"],
                    str(image_path),
                    str(thumb_path),
                    task["plan"],
                    task["tokens_charged"],
                    1 if task["plan"] == "watermark" else 0,
                    1,
                    now_iso(),
                ),
            )
        execute("UPDATE tasks SET status = ?, progress = ?, updated_at = ? WHERE id = ?", ("success", 100, now_iso(), task_id))
    except Exception as exc:
        task = query_one("SELECT * FROM tasks WHERE id = ?", (task_id,))
        charged = int(task["tokens_charged"]) if task else 0
        if charged:
            refund_tokens(task_id, charged, f"系统生成失败，已自动退回 Token：{exc}")
        else:
            execute("UPDATE tasks SET status = ?, error_message = ?, updated_at = ? WHERE id = ?", ("failed", str(exc), now_iso(), task_id))


@app.get("/api/tasks/{task_id}")
def get_task(task_id: str) -> dict[str, Any]:
    task = row_to_dict(query_one("SELECT * FROM tasks WHERE id = ? AND user_id = ?", (task_id, DEMO_USER_ID)))
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    albums = [serialize_album(row) for row in query_all("SELECT * FROM albums WHERE task_id = ? ORDER BY created_at", (task_id,))]
    return {"task": task, "albums": albums}


@app.get("/api/albums")
def get_albums() -> dict[str, Any]:
    rows = query_all("SELECT * FROM albums WHERE user_id = ? ORDER BY created_at DESC", (DEMO_USER_ID,))
    return {"albums": [serialize_album(row) for row in rows]}


@app.get("/api/token/transactions")
def get_transactions() -> dict[str, Any]:
    rows = query_all("SELECT * FROM token_transactions WHERE user_id = ? ORDER BY created_at DESC LIMIT 100", (DEMO_USER_ID,))
    return {"transactions": [row_to_dict(row) for row in rows]}


@app.post("/api/albums/{album_id}/upgrade")
def upgrade_album(album_id: str) -> dict[str, Any]:
    album = query_one("SELECT * FROM albums WHERE id = ? AND user_id = ?", (album_id, DEMO_USER_ID))
    if not album:
        raise HTTPException(status_code=404, detail="相册不存在")
    if not album["has_watermark"]:
        return {"album": serialize_album(album), "already_hd": True}

    with DB_LOCK:
        conn = db()
        try:
            balance_after = debit_tokens(conn, album["task_id"], "watermark", 100_000)
            cursor = c_execute(
                conn,
                """
                UPDATE albums
                SET plan = ?, tokens_consumed = tokens_consumed + ?, has_watermark = ?
                WHERE id = ?
                """,
                ("hd", 100_000, 0, album_id),
            )
            if DB_BACKEND == "mysql":
                cursor.close()
            conn.commit()
        finally:
            conn.close()
    return {"album": serialize_album(query_one("SELECT * FROM albums WHERE id = ?", (album_id,))), "balance_after": balance_after}


@app.delete("/api/albums/{album_id}")
def delete_album(album_id: str) -> dict[str, Any]:
    album = query_one("SELECT * FROM albums WHERE id = ? AND user_id = ?", (album_id, DEMO_USER_ID))
    if not album:
        raise HTTPException(status_code=404, detail="相册不存在")
    Path(album["image_path"]).unlink(missing_ok=True)
    Path(album["thumbnail_path"]).unlink(missing_ok=True)
    execute("DELETE FROM albums WHERE id = ?", (album_id,))
    return {"ok": True}


@app.post("/api/dev/reset")
def reset_demo_data() -> dict[str, bool]:
    for directory in (UPLOAD_DIR, RESULT_DIR, THUMB_DIR):
        if directory.exists():
            shutil.rmtree(directory)
        directory.mkdir(parents=True, exist_ok=True)
    init_db()
    with DB_LOCK:
        conn = db()
        try:
            for sql in ("DELETE FROM albums", "DELETE FROM photos", "DELETE FROM tasks", "DELETE FROM token_transactions", "DELETE FROM users"):
                cursor = c_execute(conn, sql)
                if DB_BACKEND == "mysql":
                    cursor.close()
            ts = now_iso()
            for cursor in (
                c_execute(
                    conn,
                    """
                    INSERT INTO users
                    (id, nickname, token_balance, gift_token_balance, paid_token_balance, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (DEMO_USER_ID, "体验用户", 1_000_000, 1_000_000, 0, ts, ts),
                ),
                c_execute(
                    conn,
                    """
                    INSERT INTO token_transactions
                    (id, user_id, type, amount, balance_after, related_task_id, description, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (new_id("tx"), DEMO_USER_ID, "gift", 1_000_000, 1_000_000, None, "新用户赠送 Token", ts),
                ),
            ):
                if DB_BACKEND == "mysql":
                    cursor.close()
            conn.commit()
        finally:
            conn.close()
    return {"ok": True}
