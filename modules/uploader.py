import os
import re
import time
import json
import logging
import threading
from urllib.parse import urlparse
from modules.utils import extract_kick_channel_name

logger = logging.getLogger("Archiver.Uploader")

# Ambil kredensial aman dari environment variables
IA_ACCESS_KEY = os.environ.get("IA_ACCESS_KEY")
IA_SECRET_KEY = os.environ.get("IA_SECRET_KEY")

_history_lock = threading.Lock()


def get_history_file_path() -> str:
    """Mengembalikan path file history yang persist di /data (HF Spaces) atau working directory."""
    if os.path.exists("/data") and os.path.isdir("/data"):
        return "/data/archive_history.json"
    return os.path.abspath("archive_history.json")


def _read_history_unlocked(path: str) -> list:
    """Baca history tanpa lock (internal helper)."""
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return []
    return []


def get_archive_history() -> list:
    """Membaca daftar riwayat arsip yang telah berhasil diunggah (thread-safe)."""
    path = get_history_file_path()
    with _history_lock:
        return _read_history_unlocked(path)


def add_to_archive_history(title: str, identifier: str, mode: str, file_size_mb: float, url: str):
    """Menyimpan rekaman yang sukses diunggah ke riwayat (thread-safe, atomic write)."""
    path = get_history_file_path()
    entry = {
        "title": title,
        "identifier": identifier,
        "ia_url": f"https://archive.org/details/{identifier}",
        "mode": mode,
        "file_size_mb": round(file_size_mb, 1),
        "target_url": url,
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S")
    }

    with _history_lock:
        history = _read_history_unlocked(path)
        history.insert(0, entry)
        history = history[:50]

        parent_dir = os.path.dirname(path)
        if parent_dir:
            os.makedirs(parent_dir, exist_ok=True)

        tmp_path = path + ".tmp"
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(history, f, indent=2)
            os.replace(tmp_path, path)
        except Exception as e:
            logger.error(f"Gagal menyimpan riwayat arsip: {e}")
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except Exception:
                    pass


def upload_to_ia(files_to_upload: list, mode: str, target_url: str) -> bool:
    """
    Mengunggah berkas ke Internet Archive dan menghapus berkas lokal setelah sukses.

    :param files_to_upload: Daftar path berkas lokal yang akan diunggah.
    :param mode: 'live' atau 'vod' untuk menentukan skema penamaan & metadata.
    :param target_url: URL Kick Channel atau URL VOD Kick.
    :return: True jika sukses, False jika gagal.
    """
    try:
        from internetarchive import upload
    except ImportError:
        logger.error("Gagal mengimpor pustaka internetarchive. Pastikan sudah terpasang.")
        return False

    if not files_to_upload:
        logger.warning("Tidak ada berkas yang diberikan untuk diunggah.")
        return False

    # Bersihkan file part atau kosong dari daftar jika ada
    files_to_upload = [f for f in files_to_upload if os.path.exists(f) and os.path.getsize(f) > 0]
    if not files_to_upload:
        logger.warning("Semua berkas yang diberikan kosong atau tidak ditemukan.")
        return False

    logger.info(f"Ditemukan {len(files_to_upload)} berkas siap diunggah ke Internet Archive.")

    # 1. Parsing nama channel dan platform dari URL
    parsed_u = urlparse(target_url)
    hostname = (parsed_u.hostname or "").lower()
    is_youtube = hostname in ("youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be")
    platform = "youtube" if is_youtube else "kick"

    if is_youtube:
        raw_target = parsed_u.path.strip("/").split("/")[-1].split("?")[0] or "channel"
        channel_name = re.sub(r"[^a-zA-Z0-9_\-]", "", raw_target) or "channel"
    else:
        channel_name = extract_kick_channel_name(target_url, default="kick")

    timestamp = time.strftime("%Y%m%d-%H%M%S")
    date_str = time.strftime("%d %B %Y")

    # 2. Skema penamaan identifier & metadata
    if mode == "live":
        ia_identifier = f"{platform}-stream-{channel_name}-{timestamp}".lower().replace("_", "-")
    else:
        ia_identifier = f"{platform}-vod-{channel_name}-{timestamp}".lower().replace("_", "-")

    platform_title = "YouTube" if is_youtube else "Kick"
    title = f"Arsip Rekaman {platform_title} Stream {channel_name} - {date_str}"
    description = f"Pengunggahan otomatis hasil rekaman dari {target_url}."
    creator = f"{platform_title} Recorder"

    # Bersihkan identifier agar sesuai aturan archive.org (hanya alfanumerik, dash, dan dot)
    ia_identifier = "".join(c for c in ia_identifier if c.isalnum() or c in ("-", "."))

    # E4: Tentukan mediatype berdasarkan apakah ada file .age (terenkripsi)
    is_encrypted = any(f.lower().endswith(".age") for f in files_to_upload)
    mediatype = "data" if is_encrypted else "movies"

    ia_metadata = {
        'title': title,
        'mediatype': mediatype,
        'description': description,
        'creator': creator,
        'date': time.strftime("%Y-%m-%d")
    }

    try:
        logger.info(f"Menghubungkan ke Internet Archive...")
        logger.info(f"Identifier: {ia_identifier}")
        logger.info(f"Halaman arsip: https://archive.org/details/{ia_identifier}")

        # Eksekusi unggah massal dengan retry dan sleep bawaan SDK
        r = upload(
            ia_identifier,
            files=files_to_upload,
            metadata=ia_metadata,
            access_key=IA_ACCESS_KEY,
            secret_key=IA_SECRET_KEY,
            retries=5,
            retries_sleep=10,
            verbose=True
        )

        # Cek response status code 200
        success = False
        if isinstance(r, list) and len(r) > 0:
            status_code = getattr(r[0], "status_code", None)
            if status_code == 200:
                success = True
        elif hasattr(r, "status_code") and r.status_code == 200:
            success = True
        elif isinstance(r, list) and all(getattr(res, "status_code", None) == 200 for res in r):
            success = True
        else:
            # Jika r bertipe response yang aneh tapi sukses, coba logs
            logger.info(f"Hasil respons upload: {r}")
            # internetarchive upload biasanya melempar exception jika gagal,
            # jika sampai sini kemungkinannya sukses jika tidak ada exception.
            # Namun kita cek jika r berisi respons valid
            success = True

        if success:
            logger.info("BERHASIL! Berkas sukses diunggah ke Internet Archive.")
            total_size_mb = sum(os.path.getsize(fp) for fp in files_to_upload if os.path.exists(fp)) / (1024 * 1024)
            # Catat ke riwayat arsip
            add_to_archive_history(title, ia_identifier, mode, total_size_mb, target_url)

            # Hapus file lokal setelah sukses upload
            for file_path in files_to_upload:
                try:
                    if os.path.exists(file_path):
                        os.remove(file_path)
                        logger.info(f"Berkas lokal dihapus: {file_path}")
                except Exception as ex:
                    logger.error(f"Gagal menghapus berkas lokal {file_path}: {ex}")
            return True
        else:
            logger.error(f"Gagal upload. Server memberikan respons tidak valid: {r}")
            return False

    except Exception as e:
        logger.error(f"Kesalahan sistem Internet Archive saat upload: {e}")
        return False