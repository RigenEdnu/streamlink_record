import os
import re
import json
import logging
import urllib.request
import urllib.error
from typing import List, Tuple, Optional

logger = logging.getLogger("Archiver.Utils")

HTTP_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/json"
}


def resolve_kick_vod_m3u8(url: str) -> Tuple[Optional[str], Optional[str]]:
    """
    Me-resolve URL VOD Kick (atau URL m3u8 langsung) ke direct master.m3u8 URL dan judul video.

    :param url: URL VOD Kick, API Kick video URL, atau direct .m3u8
    :return: Tuple (m3u8_url, session_title)
    """
    if not url or not url.strip():
        return None, None
    url = url.strip()

    # Jika sudah merupakan URL direct m3u8
    if ".m3u8" in url:
        return url, "Direct Stream"

    # 1. Coba ekstraksi UUID murni jika ada (misal format 8-4-4-4-12 hex)
    uuid_match = re.search(r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})", url)
    if uuid_match:
        uuid_str = uuid_match.group(1)
        try:
            api_video_url = f"https://kick.com/api/v1/video/{uuid_str}"
            req = urllib.request.Request(api_video_url, headers=HTTP_HEADERS)
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode())
                source = data.get("source")
                if source:
                    title = data.get("livestream", {}).get("session_title") or data.get("slug") or "Kick VOD"
                    logger.info(f"Berhasil resolve single VOD by UUID '{title}': {source}")
                    return source, title
        except Exception as e:
            logger.debug(f"Direct v1/video/{uuid_str} lookup: {e}")

    # 2. Parsing channel name dan video id/slug dari URL Kick
    match = re.search(r"kick\.com/([^/]+)/videos?/([^/?#]+)", url, re.IGNORECASE)
    if not match:
        logger.warning(f"Format URL VOD Kick tidak dikenali: {url}")
        return None, None

    channel, video_ref = match.groups()

    try:
        api_url = f"https://kick.com/api/v2/channels/{channel}/videos"
        req = urllib.request.Request(api_url, headers=HTTP_HEADERS)
        with urllib.request.urlopen(req, timeout=12) as resp:
            videos = json.loads(resp.read().decode())

        for v in videos:
            vid_id = str(v.get("id", ""))
            slug = str(v.get("slug", ""))
            sub_vid = v.get("video") or {}
            sub_id = str(sub_vid.get("id", ""))
            sub_uuid = str(sub_vid.get("uuid", ""))

            if (video_ref == vid_id or
                video_ref == slug or
                video_ref in slug or
                video_ref == sub_id or
                video_ref == sub_uuid or
                (len(video_ref) > 8 and video_ref[:8] in slug)):
                source = v.get("source")
                title = v.get("session_title", "Kick VOD")
                logger.info(f"Berhasil menemukan m3u8 untuk video '{title}': {source}")
                return source, title

        logger.warning(f"Video {video_ref} tidak ditemukan di daftar VOD channel {channel}.")
        return None, None
    except Exception as e:
        logger.error(f"Gagal resolve Kick VOD via API: {e}")
        return None, None


def parse_m3u8_variants(m3u8_url: str) -> List[str]:
    """
    Membaca master.m3u8 dan mem-parsing daftar resolusi/kualitas yang tersedia (termasuk 60fps).

    :param m3u8_url: URL master .m3u8
    :return: List nama varian resolusi, contoh: ['1080p60', '720p60', '480p', 'best', 'worst']
    """
    if not m3u8_url:
        return ["best", "1080p60", "1080p", "720p60", "720p", "480p", "worst"]

    try:
        req = urllib.request.Request(m3u8_url, headers=HTTP_HEADERS)
        with urllib.request.urlopen(req, timeout=10) as resp:
            content = resp.read().decode()

        variants = []
        for line in content.splitlines():
            if line.startswith("#EXT-X-STREAM-INF:"):
                res_m = re.search(r"RESOLUTION=(\d+x\d+)", line)
                fps_m = re.search(r"FRAME-RATE=([\d.]+)", line)
                vid_m = re.search(r"VIDEO=\"([^\"]+)\"", line)

                height = res_m.group(1).split("x")[1] if res_m else ""
                fps = round(float(fps_m.group(1))) if fps_m else None

                if height and fps:
                    name = f"{height}p{fps}" if fps > 30 else f"{height}p"
                elif vid_m:
                    name = vid_m.group(1)
                else:
                    name = "source"

                if name not in variants:
                    variants.append(name)

        if variants:
            if "best" not in variants:
                variants.insert(0, "best")
            if "worst" not in variants:
                variants.append("worst")
            return variants
    except Exception as e:
        logger.warning(f"Gagal parsing master.m3u8 variants: {e}")

    return ["best", "1080p60", "1080p", "720p60", "720p", "480p", "worst"]


def safe_remove_file(file_path: str) -> bool:
    """
    Menghapus file dengan aman dan proper error handling.

    :param file_path: Path ke file yang akan dihapus.
    :return: True jika berhasil dihapus atau file tidak ada, False jika gagal.
    """
    if not file_path:
        return False

    if not os.path.exists(file_path):
        return True

    try:
        os.remove(file_path)
        logger.debug(f"File berhasil dihapus: {file_path}")
        return True
    except PermissionError as e:
        logger.error(f"Gagal menghapus file (permission denied): {file_path} - {e}")
        return False
    except OSError as e:
        logger.error(f"Gagal menghapus file: {file_path} - {e}")
        return False


def safe_create_directory(dir_path: str) -> bool:
    """
    Membuat direktori dengan aman jika belum ada.

    :param dir_path: Path ke direktori yang akan dibuat.
    :return: True jika berhasil atau sudah ada, False jika gagal.
    """
    if not dir_path:
        return False

    if os.path.exists(dir_path):
        return True

    try:
        os.makedirs(dir_path, exist_ok=True)
        logger.debug(f"Direktori berhasil dibuat: {dir_path}")
        return True
    except PermissionError as e:
        logger.error(f"Gagal membuat direktori (permission denied): {dir_path} - {e}")
        return False
    except OSError as e:
        logger.error(f"Gagal membuat direktori: {dir_path} - {e}")
        return False
