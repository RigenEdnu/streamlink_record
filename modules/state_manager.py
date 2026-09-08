import os
import json
import logging

logger = logging.getLogger("Archiver.State")

def get_state_file_path() -> str:
    # Cek apakah persistent storage (/data) tersedia di Hugging Face Spaces
    if os.path.exists("/data") and os.path.isdir("/data"):
        return "/data/state.json"
    return os.path.abspath("state.json")

def save_state(mode: str, url: str, quality: str, status: str, output_format: str = "mp4") -> bool:
    path = get_state_file_path()
    state = {
        "mode": mode,
        "url": url,
        "quality": quality,
        "status": status,
        "output_format": output_format
    }
    try:
        # Buat direktori induk jika belum ada
        parent_dir = os.path.dirname(path)
        if parent_dir and not os.path.exists(parent_dir):
            os.makedirs(parent_dir, exist_ok=True)

        with open(path, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=4)
        logger.info(f"State berhasil disimpan ke {path}: {state}")
        return True
    except Exception as e:
        logger.error(f"Gagal menyimpan state ke {path}: {e}")
        return False

def load_state() -> dict:
    path = get_state_file_path()
    if not os.path.exists(path):
        return {"mode": "live", "url": "", "quality": "best", "status": "idle", "output_format": "mp4"}
    try:
        with open(path, "r", encoding="utf-8") as f:
            state = json.load(f)
        logger.info(f"State berhasil dimuat dari {path}: {state}")
        return state
    except Exception as e:
        logger.error(f"Gagal memuat state dari {path}: {e}")
        return {"mode": "live", "url": "", "quality": "best", "status": "idle", "output_format": "mp4"}

def clear_state() -> bool:
    return save_state("live", "", "best", "idle", "mp4")


def get_queue_file_path() -> str:
    if os.path.exists("/data") and os.path.isdir("/data"):
        return "/data/queue_state.json"
    return os.path.abspath("queue_state.json")


def save_queue(queue_items: list) -> bool:
    path = get_queue_file_path()
    try:
        parent_dir = os.path.dirname(path)
        if parent_dir and not os.path.exists(parent_dir):
            os.makedirs(parent_dir, exist_ok=True)

        with open(path, "w", encoding="utf-8") as f:
            json.dump(queue_items, f, indent=4)
        return True
    except Exception as e:
        logger.error(f"Gagal menyimpan antrean ke {path}: {e}")
        return False


def load_queue() -> list:
    path = get_queue_file_path()
    if not os.path.exists(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            items = json.load(f)
            if isinstance(items, list):
                return items
        return []
    except Exception as e:
        logger.error(f"Gagal memuat antrean dari {path}: {e}")
        return []

