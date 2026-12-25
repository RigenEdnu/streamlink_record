import logging
import os
import subprocess
import sys
from collections import deque
from logging.handlers import RotatingFileHandler
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from modules.library_checker import get_packages_status
from modules.recorder_manager import RecorderManager, validate_stream_url
from modules.uploader import get_archive_history
from modules.utils import clear_downloads_folder, get_channel_vod_list
from Web.auth import require_auth

LOG_FILE = os.getenv("LOG_FILE", "app.log")
SAVE_FOLDER = os.getenv("SAVE_FOLDER", "hasil_rekaman")
CHECK_INTERVAL = int(os.getenv("CHECK_INTERVAL", "60"))
DEFAULT_LIVE_CHANNEL = os.getenv("DEFAULT_LIVE_CHANNEL", "https://kick.com/rezaauditore")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        RotatingFileHandler(LOG_FILE, maxBytes=5 * 1024 * 1024, backupCount=2, encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)

recorder = RecorderManager(save_folder=SAVE_FOLDER, check_interval=CHECK_INTERVAL)
app = FastAPI(title="Live StreamlinkV2 Dashboard")

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
if os.path.isdir(STATIC_DIR):
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

SPAM_PATTERNS = (
    "Writing stream to output",
    "segment",
    "Opening stream:",
    "Streamlink] [",
    "Starting playback",
    "Reloading playlist",
    "Available streams:",
)


def map_state_key(status_text: str) -> str:
    s = (status_text or "").lower()
    if "merekam" in s or "mengunduh" in s:
        return "RECORDING"
    if "remux" in s:
        return "REMUXING"
    if "enkripsi" in s or "encrypt" in s:
        return "ENCRYPTING"
    if "mengunggah" in s or "upload" in s:
        return "UPLOADING"
    if "error" in s or "gagal" in s:
        return "ERROR"
    if "sukses" in s or "selesai" in s:
        return "DONE"
    return "STANDBY"


def _min_free_disk_gb() -> float:
    try:
        return float(os.getenv("MIN_FREE_DISK_GB", "1.5"))
    except ValueError:
        return 1.5


def _ensure_disk_and_idle() -> None:
    if recorder.is_active():
        raise HTTPException(status_code=409, detail="Perekaman atau job lain masih berjalan.")
    stats = recorder.get_statistics()
    free_gb = float(stats.get("disk_free_gb", 0.0))
    min_gb = _min_free_disk_gb()
    if free_gb < min_gb:
        raise HTTPException(
            status_code=507,
            detail=f"Sisa disk terlalu kecil ({free_gb:.1f} GB < batas aman {min_gb:.1f} GB).",
        )


class StartRequest(BaseModel):
    mode: Literal["live", "vod"] = "live"
    url: str
    quality: str = "480p"
    output_format: Literal["mp4", "ts"] = "mp4"


class QueueSubmitRequest(BaseModel):
    items: list[dict]
    quality: str = "480p"
    output_format: Literal["mp4", "ts"] = "mp4"


@app.get("/")
def index():
    index_path = os.path.join(STATIC_DIR, "index.html")
    if os.path.exists(index_path):
        return FileResponse(index_path)
    return {"message": "Static UI belum dibangun."}


@app.get("/api/status")
def api_status(_user: str = Depends(require_auth)):
    status_text = recorder.get_status()
    stats = recorder.get_statistics()
    queue = recorder.get_queue_status()
    return {
        "status": status_text,
        "state_key": map_state_key(status_text),
        "default_channel": DEFAULT_LIVE_CHANNEL,
        "mode": stats.get("mode", "-"),
        "quality": stats.get("quality", "-"),
        "is_recording": bool(stats.get("is_recording", False)),
        "duration_seconds": int(stats.get("duration_seconds", 0)),
        "file_size_mb": float(stats.get("file_size_mb", 0.0)),
        "bitrate_kbps": float(stats.get("bitrate_kbps", 0.0)),
        "total_uploaded_mb": float(stats.get("total_uploaded_mb", 0.0)),
        "disk_free_gb": float(stats.get("disk_free_gb", 0.0)),
        "disk_total_gb": float(stats.get("disk_total_gb", 0.0)),
        "disk_used_pct": float(stats.get("disk_used_pct", 0.0)),
        "min_free_disk_gb": _min_free_disk_gb(),
        "queue_length": len(queue) if isinstance(queue, list) else 0,
    }


@app.get("/api/logs")
def api_logs(lines: int = Query(default=80, ge=10, le=300), _user: str = Depends(require_auth)):
    if not os.path.exists(LOG_FILE):
        return {"lines": ["Log belum tersedia..."]}
    recent = deque(maxlen=lines)
    with open(LOG_FILE, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            if not any(p in line for p in SPAM_PATTERNS):
                recent.append(line.rstrip("\r\n"))
    return {"lines": list(recent) if recent else ["Belum ada aktivitas tercatat..."]}


@app.post("/api/record/start")
def api_record_start(payload: StartRequest, _user: str = Depends(require_auth)):
    ok_url, err = validate_stream_url(payload.url)
    if not ok_url:
        raise HTTPException(status_code=400, detail=err)
    _ensure_disk_and_idle()
    started = recorder.start(
        mode=payload.mode,
        url=payload.url.strip(),
        quality=payload.quality,
        output_format=payload.output_format,
    )
    if not started:
        raise HTTPException(status_code=409, detail="Gagal memulai perekaman (mungkin masih aktif).")
    return {"ok": True, "message": f"Perekaman {payload.mode.upper()} dimulai."}


@app.post("/api/record/stop")
def api_record_stop(_user: str = Depends(require_auth)):
    stopped = recorder.stop()
    return {"ok": bool(stopped), "message": "Perintah stop dikirim." if stopped else "Tidak ada perekaman aktif."}


@app.post("/api/storage/clean")
def api_storage_clean(_user: str = Depends(require_auth)):
    if recorder.is_active():
        raise HTTPException(status_code=409, detail="Tidak bisa membersihkan storage saat perekaman aktif.")
    safe_root = os.path.abspath(SAVE_FOLDER)
    deleted_count, freed_mb = clear_downloads_folder(safe_root)
    return {"ok": True, "message": f"Dihapus {deleted_count} file ({freed_mb:.1f} MB dibebaskan)."}


@app.get("/api/vod/list")
def api_vod_list(channel: str = Query(default="rezaauditore"), _user: str = Depends(require_auth)):
    items = get_channel_vod_list(channel.strip() or "rezaauditore")
    return {"items": items, "message": f"Ditemukan {len(items)} VOD." if items else "Tidak ada VOD ditemukan."}


@app.post("/api/queue/submit")
def api_queue_submit(payload: QueueSubmitRequest, _user: str = Depends(require_auth)):
    if not payload.items:
        raise HTTPException(status_code=400, detail="Daftar VOD kosong.")
    _ensure_disk_and_idle()
    added = recorder.add_batch_to_queue(
        payload.items,
        quality=payload.quality,
        output_format=payload.output_format,
    )
    return {"ok": True, "added": added, "message": f"{added} item ditambahkan ke antrean serial."}


@app.get("/api/history")
def api_history(_user: str = Depends(require_auth)):
    return {"items": get_archive_history()}


@app.get("/api/libraries")
def api_libraries(_user: str = Depends(require_auth)):
    return {"items": get_packages_status()}


@app.post("/api/libraries/update")
def api_libraries_update(_user: str = Depends(require_auth)):
    if recorder.is_active():
        raise HTTPException(status_code=409, detail="Tidak bisa update library saat perekaman aktif.")
    pkgs = [p["name"] for p in get_packages_status() if p.get("update_available")]
    if not pkgs:
        return {"ok": True, "output": "Semua package sudah versi terbaru."}
    res = subprocess.run(
        [sys.executable, "-m", "pip", "install", "--no-cache-dir", "--upgrade"] + pkgs,
        capture_output=True,
        text=True,
        timeout=300,
    )
    return {"ok": res.returncode == 0, "output": (res.stdout or "") + (res.stderr or "")}
