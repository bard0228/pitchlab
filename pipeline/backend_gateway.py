"""PitchLab Colab Background Gateway (modeled after painter-si/colab/backend_gateway.py).

Accepts audio uploads from the PitchLab PWA, immediately returns a queued job ID,
and runs Demucs AI separation + online lyrics lookup + Drive upload in BackgroundTasks
so mobile Chrome switching apps or locking the screen never interrupts processing.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import re
import shutil
import tempfile
from typing import Any, Callable
import uuid
from zoneinfo import ZoneInfo

from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware

try:
    from pipeline.process_song import process_audio_to_package
except ImportError:
    from process_song import process_audio_to_package


TAIPEI_TZ = ZoneInfo("Asia/Taipei")

app = FastAPI(title="PitchLab Colab Gateway", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

JOBS: dict[str, dict[str, Any]] = {}
WORK_ROOT = Path(tempfile.gettempdir()) / "pitchlab_gateway_jobs"
WORK_ROOT.mkdir(parents=True, exist_ok=True)

# Colab launcher sets this callback: (zip_path: Path) -> {"id": str, "name": str}
UPLOAD_TO_DRIVE_FN: Callable[[Path], dict[str, Any]] | None = None


def _now_iso() -> str:
    return datetime.now(TAIPEI_TZ).isoformat()


def _sanitize_title(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|]+', "_", (name or "").strip()).strip()
    return cleaned or "song"


def _run_separation_job(
    job_id: str,
    src_path: Path,
    song_title: str,
    artist: str,
    lyrics_mode: str,
    separator: str = "demucs",
) -> None:
    job = JOBS[job_id]
    out_zip = src_path.parent / f"{song_title}.zip"
    try:
        job["status"] = "running"
        job["progress"] = 20
        job["message"] = "雲端 AI 分軌與線上歌詞搜尋中..."
        job["updatedAt"] = _now_iso()

        meta = process_audio_to_package(
            source_path=src_path,
            out_zip=out_zip,
            title=song_title,
            artist=artist,
            separator=separator,
            lyrics_mode=lyrics_mode,
        )

        drive_file = None
        if UPLOAD_TO_DRIVE_FN is not None and out_zip.exists():
            job["progress"] = 85
            job["message"] = "正在上傳至 Google Drive PitchLab_Songs..."
            job["updatedAt"] = _now_iso()
            drive_file = UPLOAD_TO_DRIVE_FN(out_zip)

        job["status"] = "completed"
        job["progress"] = 100
        job["message"] = "AI 分軌完成，準備匯入歌庫"
        job["meta"] = meta
        job["driveFile"] = drive_file
        job["updatedAt"] = _now_iso()
    except Exception as exc:
        job["status"] = "failed"
        job["progress"] = 0
        job["message"] = f"分軌失敗：{exc}"
        job["error"] = str(exc)
        job["updatedAt"] = _now_iso()
    finally:
        shutil.rmtree(src_path.parent, ignore_errors=True)


@app.get("/health")
def health() -> dict[str, Any]:
    return {"ok": True, "service": "pitchlab-gateway", "time": _now_iso()}


@app.get("/jobs")
def list_jobs() -> dict[str, Any]:
    ordered = sorted(JOBS.values(), key=lambda j: j["createdAt"], reverse=True)[:20]
    return {"ok": True, "jobs": ordered}


@app.get("/jobs/{job_id}")
def get_job(job_id: str) -> dict[str, Any]:
    job = JOBS.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="找不到該分軌任務")
    return {"ok": True, "job": job}


@app.post("/jobs/separate")
async def create_separation_job(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    title: str = Form(""),
    artist: str = Form(""),
    lyrics_mode: str = Form("auto"),
    separator: str = Form("demucs"),
) -> dict[str, Any]:
    if lyrics_mode not in ("auto", "online", "whisper", "none"):
        lyrics_mode = "auto"
    if separator not in ("auto", "demucs", "spectral"):
        separator = "demucs"

    job_id = f"job-{uuid.uuid4().hex[:10]}"
    job_dir = WORK_ROOT / job_id
    job_dir.mkdir(parents=True, exist_ok=True)

    raw_name = Path(file.filename or "song.mp3").name
    src_path = job_dir / raw_name
    content = await file.read()
    if not content:
        shutil.rmtree(job_dir, ignore_errors=True)
        raise HTTPException(status_code=400, detail="上傳的音檔為空")
    src_path.write_bytes(content)

    song_title = _sanitize_title(title or Path(raw_name).stem)
    now = _now_iso()
    job = {
        "id": job_id,
        "title": song_title,
        "artist": artist.strip(),
        "status": "queued",
        "progress": 5,
        "message": "已送出至雲端背景佇列（可切換 App 不中斷）",
        "driveFile": None,
        "error": None,
        "createdAt": now,
        "updatedAt": now,
    }
    JOBS[job_id] = job
    background_tasks.add_task(
        _run_separation_job,
        job_id,
        src_path,
        song_title,
        artist.strip(),
        lyrics_mode,
        separator,
    )
    return {"ok": True, "job": job}
