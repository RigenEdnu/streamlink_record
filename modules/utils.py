import os
import re
import json
import logging
import subprocess
import urllib.request
import urllib.error
from typing import List, Tuple, Optional

logger = logging.getLogger("Archiver.Utils")

HTTP_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/json"
}


def remux_ts_to_mp4(ts_path: str) -> Optional[str]:
    """
    Melakukan lossless remux dari .ts ke .mp4 menggunakan FFmpeg (-c copy).
    Sangat cepat (hanya hitungan detik) dan menyisipkan +faststart untuk streaming web.

    :param ts_path: Path berkas .ts yang sudah selesai diunduh.
    :return: Path berkas .mp4 jika berhasil, atau None jika gagal.
    """
    if not ts_path or not os.path.exists(ts_path) or os.path.getsize(ts_path) == 0:
        logger.error(f"Berkas .ts tidak valid untuk remux: {ts_path}")
        return None

    mp4_path = os.path.splitext(ts_path)[0] + ".mp4"
    logger.info(f"[Remux] Mengubah wadah container .ts -> .mp4 (Lossless): {ts_path} -> {mp4_path}")

    cmd = [
        "ffmpeg", "-y",
        "-i", ts_path,
        "-c", "copy",
        "-movflags", "+faststart",
        mp4_path
    ]

    try:
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=600)
        if res.returncode == 0 and os.path.exists(mp4_path) and os.path.getsize(mp4_path) > 0:
            logger.info(f"[Remux] Sukses membuat berkas MP4: {mp4_path} ({os.path.getsize(mp4_path)/(1024*1024):.1f} MB)")
            # Hapus file .ts asli untuk menghemat ruang disk
            safe_remove_file(ts_path)
            return mp4_path
        else:
            logger.error(f"[Remux] FFmpeg gagal mengonversi ke MP4: {res.stderr}")
            return None
    except Exception as e:
        logger.error(f"[Remux] Terjadi kesalahan saat remux FFmpeg: {e}")
        return None


def sniff_m3u8_with_playwright(url: str, timeout_sec: int = 15) -> Tuple[Optional[str], Optional[str]]:
    """
    Menggunakan Playwright Headless Browser untuk mencegat (sniff) URL master .m3u8 langsung dari network traffic Kick.
    Sama persis seperti cara kerja ekstensi IDM.

    :param url: URL halaman VOD Kick
    :param timeout_sec: Maksimal waktu tunggu network sniffing (detik)
    :return: Tuple (m3u8_url, session_title)
    """
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        logger.warning("Playwright belum terpasang. Lewati browser sniffer.")
        return None, None

    logger.info(f"[Sniffer] Membuka Playwright browser untuk menangkap m3u8 dari {url}...")
    found_m3u8 = None
    page_title = None

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(
                headless=True,
                args=["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage", "--disable-gpu"]
            )
            context = browser.new_context(
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            )
            page = context.new_page()

            # Mencegat semua request URL jaringan
            def handle_request(request):
                nonlocal found_m3u8
                req_url = request.url
                if ".m3u8" in req_url and ("master.m3u8" in req_url or "playlist.m3u8" in req_url or "stream.kick.com" in req_url):
                    if not found_m3u8:
                        logger.info(f"[Sniffer] Menemukan master .m3u8: {req_url}")
                        found_m3u8 = req_url

            page.on("request", handle_request)

            try:
                page.goto(url, wait_until="domcontentloaded", timeout=timeout_sec * 1000)
                page_title = page.title()

                import time
                start_t = time.time()
                while not found_m3u8 and (time.time() - start_t) < timeout_sec:
                    page.wait_for_timeout(500)

            except Exception as nav_e:
                logger.debug(f"[Sniffer] Navigasi browser selesai/interrupted: {nav_e}")
            finally:
                browser.close()

        if found_m3u8:
            logger.info(f"[Sniffer] Berhasil menangkap direct stream m3u8: {found_m3u8}")
            return found_m3u8, page_title or "Kick VOD"
    except Exception as e:
        logger.error(f"[Sniffer] Kesalahan saat menjalankan Playwright sniffer: {e}")

    return None, None


def resolve_kick_vod_m3u8(url: str) -> Tuple[Optional[str], Optional[str]]:
    """
    Me-resolve URL VOD Kick (atau URL m3u8 langsung) ke direct master.m3u8 URL dan judul video.
    Menggunakan alur bertingkat: Direct API -> Deep Match -> Playwright Network Sniffer (IDM-like).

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

    # 2. Parsing channel name dan video id/slug dari URL Kick via API list channel
    match = re.search(r"kick\.com/([^/]+)/videos?/([^/?#]+)", url, re.IGNORECASE)
    if match:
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
        except Exception as e:
            logger.debug(f"Gagal resolve Kick VOD via API list: {e}")

    # 3. Fallback Ultimate: Gunakan Playwright Sniffer (menangkap network traffic seperti IDM)
    logger.info("Mencoba fallback ke Playwright Sniffer untuk menangkap m3u8 dari browser network...")
    sniffed_m3u8, title = sniff_m3u8_with_playwright(url)
    if sniffed_m3u8:
        return sniffed_m3u8, title

    logger.warning(f"Video {url} tidak dapat di-resolve melalui API maupun Sniffer.")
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
