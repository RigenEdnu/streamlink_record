import os
import re
import json
import logging
import subprocess
import urllib.request
import urllib.error
from typing import List, Tuple, Optional
from urllib.parse import urlparse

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


def is_encryption_required() -> bool:
    """
    Cek apakah enkripsi wajib berdasarkan environment variable REQUIRE_ENCRYPTION.

    :return: True jika enkripsi wajib (nilai '1', 'true', 'yes', 'on'), False selainnya.
    """
    val = os.getenv("REQUIRE_ENCRYPTION", "true").strip().lower()
    return val in ("1", "true", "yes", "on")


def validate_age_public_key(public_key: str) -> bool:
    """
    Validasi format public key age (bech32).

    :param public_key: Public key string (harus diawali 'age1' diikuti 50+ karakter bech32 lowercase).
    :return: True jika valid, False jika tidak.
    """
    if not public_key or not isinstance(public_key, str):
        return False
    key = public_key.strip()
    return bool(re.match(r"^age1[0-9a-z]{50,}$", key))


def encrypt_file_with_age(input_path: str, public_key: str) -> Optional[str]:
    """
    Enkripsi file menggunakan age public key. File asli dihapus jika berhasil.

    :param input_path: Path file yang akan dienkripsi.
    :param public_key: Public key age (format 'age1...').
    :return: Path file terenkripsi (.age) jika berhasil, None jika gagal.
    """
    if not input_path or not os.path.exists(input_path) or os.path.getsize(input_path) == 0:
        logger.error(f"Berkas input tidak valid untuk enkripsi: {input_path}")
        return None

    key = (public_key or "").strip()
    if not validate_age_public_key(key):
        logger.error("AGE_PUBLIC_KEY tidak valid atau kosong. Enkripsi dibatalkan.")
        return None

    age_path = input_path + ".age"
    logger.info(f"[Encrypt] Mengenkripsi {input_path} -> {age_path}")

    try:
        res = subprocess.run(
            ["age", "-r", key, "-o", age_path, input_path],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=3600,
        )
        if res.returncode == 0 and os.path.exists(age_path) and os.path.getsize(age_path) > 0:
            size_mb = os.path.getsize(age_path) / (1024 * 1024)
            logger.info(f"[Encrypt] Sukses mengenkripsi: {age_path} ({size_mb:.1f} MB)")
            safe_remove_file(input_path)
            return age_path
        else:
            logger.error(f"[Encrypt] age gagal (code={res.returncode}): {res.stderr}")
            safe_remove_file(age_path)
            return None
    except subprocess.TimeoutExpired:
        logger.error(f"[Encrypt] Timeout enkripsi setelah 3600 detik: {input_path}")
        safe_remove_file(age_path)
        return None
    except OSError as e:
        logger.error(f"[Encrypt] Kesalahan OS saat menjalankan age: {e}")
        safe_remove_file(age_path)
        return None
    except Exception as e:
        logger.error(f"[Encrypt] Terjadi kesalahan tidak terduga: {e}")
        safe_remove_file(age_path)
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
                if ".m3u8" in req_url:
                    if not found_m3u8:
                        logger.info(f"[Sniffer] Menemukan master .m3u8: {req_url}")
                        found_m3u8 = req_url

            page.on("request", handle_request)
            page.on("response", lambda response: handle_request(response.request))

            try:
                page.goto(url, wait_until="commit", timeout=timeout_sec * 1000)
                try:
                    page_title = page.title()
                except Exception:
                    page_title = None

                # Jika video butuh trigger play atau interaksi player
                try:
                    page.wait_for_selector("video", timeout=3000)
                    page.evaluate("() => { const v = document.querySelector('video'); if (v) v.play(); }")
                except Exception:
                    pass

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

    matched_title = None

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
                    matched_title = v.get("session_title") or matched_title
                    source = v.get("source")
                    if source:
                        title = matched_title or "Kick VOD"
                        logger.info(f"Berhasil menemukan m3u8 untuk video '{title}': {source}")
                        return source, title
                    logger.warning(f"Video '{matched_title or 'Kick VOD'}' ditemukan di API list, tapi field source kosong. Lanjut ke fallback HTML/Sniffer.")
        except Exception as e:
            logger.debug(f"Gagal resolve Kick VOD via API list: {e}")

    # 2b. Fallback ringan: ambil URL master.m3u8 langsung dari HTML halaman VOD Kick
    try:
        req = urllib.request.Request(url, headers={**HTTP_HEADERS, "Accept": "text/html,application/xhtml+xml"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            page_html = resp.read().decode("utf-8", errors="ignore").replace("\\/", "/")
        m3u8_matches = re.findall(r'https?://[^"\'\s\\<>]+\.m3u8[^"\'\s\\<>]*', page_html)
        if m3u8_matches:
            preferred = [m for m in m3u8_matches if "stream.kick.com" in m and "master.m3u8" in m]
            chosen = preferred[0] if preferred else m3u8_matches[0]
            if not matched_title:
                t_match = re.search(r"<title[^>]*>(.*?)</title>", page_html, re.IGNORECASE | re.DOTALL)
                if t_match:
                    matched_title = re.sub(r"\s+", " ", t_match.group(1)).strip()
            title = matched_title or "Kick VOD"
            logger.info(f"Berhasil extract m3u8 dari HTML untuk '{title}': {chosen}")
            return chosen, title
    except Exception as e:
        logger.debug(f"Gagal extract Kick VOD m3u8 dari HTML: {e}")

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


def clear_downloads_folder(folder_path: str = "hasil_rekaman") -> Tuple[int, float]:
    """
    Menghapus semua file download sementara yang ada di folder hasil rekaman untuk mengosongkan disk storage.

    :param folder_path: Path folder rekaman
    :return: Tuple (jumlah_file_terhapus, total_ukuran_mb_dibersihkan)
    """
    if not os.path.exists(folder_path):
        return 0, 0.0

    deleted_count = 0
    cleaned_bytes = 0

    try:
        for filename in os.listdir(folder_path):
            file_path = os.path.join(folder_path, filename)
            if os.path.isfile(file_path):
                try:
                    file_size = os.path.getsize(file_path)
                    os.remove(file_path)
                    deleted_count += 1
                    cleaned_bytes += file_size
                    logger.info(f"[Storage Cleanup] Berkas dihapus: {file_path} ({file_size/(1024*1024):.1f} MB)")
                except Exception as e:
                    logger.error(f"[Storage Cleanup] Gagal menghapus {file_path}: {e}")
    except Exception as e:
        logger.error(f"[Storage Cleanup] Error membaca direktori {folder_path}: {e}")

    cleaned_mb = round(cleaned_bytes / (1024 * 1024), 2)
    return deleted_count, cleaned_mb


def get_channel_vod_list(channel_name: str = "rezaauditore") -> List[dict]:
    """
    Mengambil daftar VOD terbaru lengkap dengan thumbnail, judul, durasi, dan status sub-only.

    :param channel_name: Nama channel Kick
    :return: List dictionary metadata video
    """
    channel_clean = channel_name.strip("/").split("/")[-1].split("?")[0]
    api_url = f"https://kick.com/api/v2/channels/{channel_clean}/videos"
    vod_list = []

    try:
        req = urllib.request.Request(api_url, headers=HTTP_HEADERS)
        with urllib.request.urlopen(req, timeout=12) as resp:
            data = json.loads(resp.read().decode())

        for v in data:
            sub = v.get("video") or {}
            duration_ms = v.get("duration", 0)
            duration_sec = duration_ms // 1000 if duration_ms > 1000 else duration_ms
            hours = duration_sec // 3600
            mins = (duration_sec % 3600) // 60
            secs = duration_sec % 60
            duration_str = f"{hours:02d}:{mins:02d}:{secs:02d}" if hours > 0 else f"{mins:02d}:{secs:02d}"

            # Cek status sub-only atau private
            is_sub_only = bool(v.get("is_mature", False) or sub.get("is_private", False) or v.get("subscription_only", False))

            # URL VOD resmi
            slug = v.get("slug")
            sub_uuid = sub.get("uuid")
            vod_id = v.get("id")
            video_ref = sub_uuid or slug or str(vod_id)
            vod_web_url = f"https://kick.com/{channel_clean}/videos/{video_ref}"

            # Thumbnail
            thumb = v.get("thumbnail") or {}
            thumb_url = thumb.get("src") or (thumb.get("url") if isinstance(thumb, dict) else str(thumb))
            if not thumb_url or not thumb_url.startswith("http"):
                thumb_url = "https://kick.com/favicon.ico"

            vod_list.append({
                "id": str(vod_id),
                "title": v.get("session_title") or slug or "Kick VOD",
                "duration_str": duration_str,
                "created_at": v.get("created_at", "-")[:10],
                "views": v.get("views", 0),
                "is_sub_only": is_sub_only,
                "thumbnail_url": thumb_url,
                "vod_url": vod_web_url,
                "source_m3u8": v.get("source")
            })
    except Exception as e:
        logger.error(f"Gagal mengambil daftar VOD channel {channel_clean}: {e}")

    return vod_list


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


def extract_kick_channel_name(url: str, default: str = "kick") -> str:
    """
    Ekstrak nama channel Kick dari URL dengan parsing yang benar.

    :param url: URL Kick (channel live, VOD, atau m3u8)
    :param default: Default channel name jika gagal parse
    :return: Nama channel yang sudah dibersihkan atau default
    """
    if not url:
        return default

    # Jika URL adalah direct m3u8, tidak bisa ekstrak channel name
    if ".m3u8" in url.lower():
        return default

    try:
        parsed = urlparse(url)
        path = parsed.path.strip("/")
        if not path:
            return default

        parts = [p for p in path.split("/") if p]
        if not parts:
            return default

        # Jika path diawali "video" atau "videos", bukan channel name
        if parts[0].lower() in ("video", "videos"):
            return default

        # Ambil segment pertama sebagai channel name
        channel = parts[0]
        # Bersihkan karakter non-alfanumeric kecuali underscore dan dash
        channel = re.sub(r"[^a-zA-Z0-9_\-]", "", channel)
        return channel or default

    except Exception:
        return default


def resolve_kick_live_m3u8(url: str) -> Optional[str]:
    """
    Resolve direct m3u8 URL untuk Kick Live Stream via API v2 channels endpoint.
    Tidak memanggil Playwright sniffer - hanya API call yang cepat.

    :param url: URL channel Kick live (misal: https://kick.com/rezaauditore)
    :return: Direct m3u8 playback_url jika live, None jika offline/error
    """
    if not url:
        return None

    channel_name = extract_kick_channel_name(url, default="")
    if not channel_name:
        logger.debug(f"[Live Resolver] Tidak bisa ekstrak channel name dari: {url}")
        return None

    api_url = f"https://kick.com/api/v2/channels/{channel_name}"
    try:
        req = urllib.request.Request(api_url, headers=HTTP_HEADERS)
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode())

        livestream = data.get("livestream")
        if not livestream:
            logger.debug(f"[Live Resolver] Channel {channel_name} sedang offline (livestream=null)")
            return None

        playback_url = data.get("playback_url") or livestream.get("playback_url")
        if playback_url:
            logger.info(f"[Live Resolver] Berhasil dapat playback_url untuk {channel_name}: {playback_url}")
            return playback_url

        logger.debug(f"[Live Resolver] Channel {channel_name} live tapi tidak ada playback_url")
        return None

    except Exception as e:
        logger.debug(f"[Live Resolver] Gagal request API untuk {channel_name}: {e}")
        return None
