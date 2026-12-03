import os
import sys
import time
import logging
import re
from logging.handlers import RotatingFileHandler
from collections import deque
import threading
from urllib.parse import urlparse
import gradio as gr

# Setup logging ke console dan berkas app.log dengan rotasi (maks 5MB, 2 cadangan)
log_file = "app.log"
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        RotatingFileHandler(log_file, maxBytes=5 * 1024 * 1024, backupCount=2, encoding="utf-8"),
        logging.StreamHandler(sys.stdout)
    ]
)
logger = logging.getLogger("Archiver.Main")

# Kredensial Internet Archive dibaca dari Hugging Face Secrets / environment variables.
IA_ACCESS_KEY = os.getenv("IA_ACCESS_KEY", "")
IA_SECRET_KEY = os.getenv("IA_SECRET_KEY", "")

# Keamanan Akses: PIN / Password Proteksi
APP_PIN = os.getenv("APP_PIN", "")
APP_USER = os.getenv("APP_USER", "admin")

# Konfigurasi dari environment variables (dengan nilai default)
DEFAULT_LIVE_CHANNEL = os.getenv("DEFAULT_LIVE_CHANNEL", "https://kick.com/rezaauditore")
CHECK_INTERVAL = int(os.getenv("CHECK_INTERVAL", "60"))
SAVE_FOLDER = os.getenv("SAVE_FOLDER", "hasil_rekaman")

# Impor modul lokal
from modules.recorder_manager import RecorderManager
from modules.state_manager import load_state
from modules.library_checker import check_all_packages, check_and_update_all
from modules.utils import resolve_kick_vod_m3u8, parse_m3u8_variants, get_channel_vod_list, clear_downloads_folder
from modules.uploader import get_archive_history

# Inisialisasi Perekam dengan konfigurasi dari environment
recorder = RecorderManager(save_folder=SAVE_FOLDER, check_interval=CHECK_INTERVAL)

if not IA_ACCESS_KEY or not IA_SECRET_KEY:
    logger.warning("IA_ACCESS_KEY dan/atau IA_SECRET_KEY belum diisi di environment variables.")

def read_logs() -> str:
    """Membaca baris log penting dengan bounded deque ring buffer tanpa membaca seluruh riwayat ke memori."""
    if not os.path.exists(log_file):
        return "Log belum tersedia..."

    # Kata kunci spam yang tidak perlu ditampilkan ke user UI
    spam_patterns = (
        "Writing stream to output",
        "segment",
        "Opening stream:",
        "Streamlink] [",
        "Starting playback",
        "Reloading playlist",
        "Available streams:"
    )

    try:
        # Gunakan bounded deque agar alokasi memori konstan (O(1))
        recent_lines = deque(maxlen=60)
        with open(log_file, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                if not any(p in line for p in spam_patterns):
                    recent_lines.append(line)

        return "".join(recent_lines) if recent_lines else "Belum ada aktivitas tercatat..."
    except Exception as e:
        return f"Gagal membaca log: {e}"

def refresh_status() -> str:
    """Menampilkan status operasi dengan layout high-contrast anti-slop, clean typography & crisp border."""
    status = recorder.get_status()

    if "Merekam" in status:
        badge_bg = "#dc2626"
        badge_text = "#ffffff"
        icon = "🔴"
        dot_style = "animation: pulse 1.5s infinite;"
    elif "Mengunggah" in status:
        badge_bg = "#0284c7"
        badge_text = "#ffffff"
        icon = "☁️"
        dot_style = ""
    elif "Remuxing" in status:
        badge_bg = "#7c3aed"
        badge_text = "#ffffff"
        icon = "⚡"
        dot_style = ""
    elif status == "Sukses":
        badge_bg = "#059669"
        badge_text = "#ffffff"
        icon = "✓"
        dot_style = ""
    elif status == "Error":
        badge_bg = "#b91c1c"
        badge_text = "#ffffff"
        icon = "⚠️"
        dot_style = ""
    else:
        badge_bg = "#334155"
        badge_text = "#f8fafc"
        icon = "•"
        dot_style = ""

    return f"""
    <style>
        @keyframes pulse {{
            0% {{ opacity: 1; }}
            50% {{ opacity: 0.3; }}
            100% {{ opacity: 1; }}
        }}
    </style>
    <div style="background: #0f172a; border: 1px solid #1e293b; border-radius: 10px; padding: 12px 18px; color: white; display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px;">
        <div style="display: flex; align-items: center; gap: 12px;">
            <span style="font-size: 14px; {dot_style}">{icon}</span>
            <div style="display: flex; align-items: baseline; gap: 8px;">
                <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 1px; color: #94a3b8; font-weight: 600;">STATUS</span>
                <span style="font-size: 15px; font-weight: 700; color: #f8fafc;">{status}</span>
            </div>
        </div>
        <div style="font-size: 11px; background: {badge_bg}; color: {badge_text}; padding: 3px 10px; border-radius: 4px; font-weight: 700; letter-spacing: 0.5px;">
            PIPELINE V2
        </div>
    </div>
    """

def format_duration(seconds: int) -> str:
    """Format durasi dari detik ke format HH:MM:SS."""
    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    secs = seconds % 60
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"

def refresh_dashboard() -> str:
    """Menampilkan dashboard metrics dengan visual slate anti-slop, border kontras tinggi, typography rapi."""
    stats = recorder.get_statistics()
    duration = format_duration(stats["duration_seconds"])
    bitrate_display = f"{stats.get('bitrate_kbps', 0):.0f} kbps" if stats.get("bitrate_kbps") else "Standby"
    speed_display = f"{stats.get('speed_mbps', 0):.2f} MB/s" if stats.get("speed_mbps") else "-"

    mode_badge = ""
    if stats["mode"] != "-":
        m_color = "#dc2626" if stats["mode"] == "live" else "#0284c7"
        mode_badge = f'<span style="background: {m_color}; color: white; padding: 2px 8px; border-radius: 4px; font-size: 10px; font-weight: 700; margin-left: 8px;">{stats["mode"].upper()}</span>'

    progress_html = ""
    if stats["is_recording"]:
        status_label = "Merekam Live Channel" if stats["mode"] == "live" else "Mengunduh VOD"
        progress_html = f"""
        <div style="margin-top: 14px; padding: 10px 14px; background: #0f172a; border: 1px solid #334155; border-radius: 6px;">
            <div style="display: flex; justify-content: space-between; font-size: 11px; font-weight: 600; color: #38bdf8; margin-bottom: 6px;">
                <span>{status_label}</span>
                <span>{speed_display}</span>
            </div>
            <div style="width: 100%; background-color: #1e293b; border-radius: 3px; height: 5px; overflow: hidden;">
                <div style="width: 100%; height: 100%; background: #38bdf8; animation: moveGradient 1.5s linear infinite;"></div>
            </div>
        </div>
        """

    disk_pct = stats.get("disk_used_pct", 0)
    disk_free = stats.get("disk_free_gb", 0)
    disk_total = stats.get("disk_total_gb", 0)
    disk_color = "#10b981" if disk_pct < 80 else ("#f59e0b" if disk_pct < 90 else "#ef4444")

    return f"""
    <style>
        @keyframes moveGradient {{
            0% {{ transform: translateX(-100%); }}
            100% {{ transform: translateX(100%); }}
        }}
    </style>
    <div style="background: #0b1120; border: 1px solid #1e293b; border-radius: 12px; padding: 18px; margin-bottom: 20px;">
        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 14px; border-bottom: 1px solid #1e293b; padding-bottom: 10px;">
            <div style="display: flex; align-items: center;">
                <span style="color: #f8fafc; font-size: 13px; font-weight: 700; letter-spacing: 0.5px; text-transform: uppercase;">Realtime Telemetry</span>
                {mode_badge}
            </div>
            <div style="font-size: 11px; color: #64748b; font-weight: 600;">
                KUALITAS: <span style="color: #38bdf8;">{stats["quality"]}</span>
            </div>
        </div>

        <div style="display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px;">
            <!-- Durasi -->
            <div style="background: #0f172a; border: 1px solid #1e293b; padding: 12px; border-radius: 8px;">
                <div style="font-size: 10px; color: #64748b; font-weight: 700; text-transform: uppercase; letter-spacing: 0.8px;">DURASI</div>
                <div style="font-size: 18px; font-weight: 800; color: #f8fafc; margin-top: 4px; font-family: monospace;">{duration}</div>
            </div>

            <!-- Ukuran File -->
            <div style="background: #0f172a; border: 1px solid #1e293b; padding: 12px; border-radius: 8px;">
                <div style="font-size: 10px; color: #64748b; font-weight: 700; text-transform: uppercase; letter-spacing: 0.8px;">UKURAN LOKAL</div>
                <div style="font-size: 18px; font-weight: 800; color: #f8fafc; margin-top: 4px; font-family: monospace;">{stats["file_size_mb"]:.1f} <span style="font-size: 11px; font-weight: 500; color: #64748b;">MB</span></div>
            </div>

            <!-- Bitrate -->
            <div style="background: #0f172a; border: 1px solid #1e293b; padding: 12px; border-radius: 8px;">
                <div style="font-size: 10px; color: #64748b; font-weight: 700; text-transform: uppercase; letter-spacing: 0.8px;">BITRATE</div>
                <div style="font-size: 18px; font-weight: 800; color: #f8fafc; margin-top: 4px; font-family: monospace;">{bitrate_display}</div>
            </div>

            <!-- Total Upload -->
            <div style="background: #0f172a; border: 1px solid #1e293b; padding: 12px; border-radius: 8px;">
                <div style="font-size: 10px; color: #64748b; font-weight: 700; text-transform: uppercase; letter-spacing: 0.8px;">TERUNGGAH</div>
                <div style="font-size: 18px; font-weight: 800; color: #38bdf8; margin-top: 4px; font-family: monospace;">{stats["total_uploaded_mb"]:.0f} <span style="font-size: 11px; font-weight: 500; color: #64748b;">MB</span></div>
            </div>
        </div>

        {progress_html}

        <div style="margin-top: 14px; padding-top: 10px; border-top: 1px solid #1e293b; display: flex; justify-content: space-between; align-items: center; font-size: 12px; color: #64748b;">
            <span>Sisa Storage Disk Space: <strong style="color: #f8fafc;">{disk_free} GB</strong> / {disk_total} GB</span>
            <div style="display: flex; align-items: center; gap: 8px; width: 180px;">
                <div style="width: 100%; background-color: #1e293b; border-radius: 3px; height: 5px; overflow: hidden;">
                    <div style="width: {disk_pct}%; background-color: {disk_color}; height: 100%;"></div>
                </div>
                <span style="font-size: 11px; font-weight: 600; color: #cbd5e1;">{disk_pct}%</span>
            </div>
        </div>
    </div>
    """

def handle_start_youtube(url_input: str, quality: str, output_format: str) -> str:
    """Memicu perekaman YouTube Live secara langsung tanpa sniffer m3u8 Playwright Kick."""
    target_url = url_input.strip()
    if not target_url:
        logger.error("Mulai rekaman YouTube gagal: URL wajib diisi.")
        return "Gagal: Masukkan URL YouTube Live (contoh: https://youtube.com/@channel/live)!"

    # Validasi bahwa URL adalah domain YouTube
    parsed = urlparse(target_url)
    hostname = (parsed.hostname or "").lower()
    if not (hostname in ("youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be") or ".m3u8" in target_url.lower()):
        return "Gagal: URL bukan YouTube atau direct .m3u8 valid!"

    success = recorder.start("live", target_url, quality, output_format)
    if success:
        logger.info(f"Perekaman YouTube Live dimulai via tombol dedicated: url={target_url}, kualitas={quality}, format={output_format}")
        return "Perekaman YouTube Live berhasil dimulai (Direct Streamlink)..."
    else:
        logger.warning("Gagal memulai perekaman YouTube. Mungkin ada proses lain yang berjalan.")
        return "Gagal memulai perekaman. Cek log untuk info lebih lanjut."

def handle_start(mode_ui: str, url_input: str, quality: str, output_format: str) -> str:
    """Membuka alur perekaman dari trigger UI."""
    mode = "live" if mode_ui == "Rekam Live" else "vod"

    target_url = url_input.strip()
    if not target_url:
        if mode == "live":
            target_url = DEFAULT_LIVE_CHANNEL
        else:
            logger.error("Mulai rekaman gagal: URL VOD wajib diisi.")
            return "Gagal: URL VOD wajib diisi!"

    success = recorder.start(mode, target_url, quality, output_format)
    if success:
        logger.info(f"Perekaman dimulai via UI: mode={mode}, url={target_url}, kualitas={quality}, format={output_format}")
        return "Perekaman berhasil dimulai..."
    else:
        logger.warning("Gagal memulai perekaman. Mungkin ada proses lain yang berjalan.")
        return "Gagal memulai perekaman. Cek log untuk info lebih lanjut."

def handle_stop() -> str:
    """Menghentikan rekaman dari trigger UI."""
    success = recorder.stop()
    if success:
        logger.info("Perekaman dihentikan via UI.")
        return "Perekaman berhasil dihentikan."
    else:
        logger.warning("Gagal menghentikan rekaman atau memang tidak ada rekaman berjalan.")
        return "Tidak ada rekaman aktif yang sedang berjalan."

def on_mode_change(mode_ui: str):
    """Menyesuaikan label input dan nilai kualitas default secara dinamis."""
    if mode_ui == "Rekam Live":
        return (
            gr.update(label="Target Channel Live", value=DEFAULT_LIVE_CHANNEL),
            gr.update(choices=["1080p60", "1080p", "720p60", "720p", "480p", "best", "worst"], value="480p")
        )
    else:
        return (
            gr.update(label="Target VOD Kick / Direct .m3u8", placeholder="https://kick.com/rezaauditore/videos/... atau kosongkan untuk pilih dari daftar"),
            gr.update(choices=["best", "1080p60", "1080p", "720p60", "720p", "480p", "worst"], value="best")
        )

def render_archive_history() -> str:
    """Menampilkan tabel riwayat arsip yang telah berhasil diunggah dengan desain dark slate anti-slop."""
    history = get_archive_history()
    if not history:
        return """
        <div style="text-align: center; padding: 40px; color: #64748b; background: #0b1120; border-radius: 8px; border: 1px dashed #1e293b;">
            <div style="font-size: 20px; margin-bottom: 6px;">📂</div>
            <div style="font-weight: 600; color: #cbd5e1;">Belum Ada Riwayat Arsip</div>
            <div style="font-size: 12px; margin-top: 4px;">Video yang berhasil diunggah akan otomatis muncul di sini.</div>
        </div>
        """

    rows_html = ""
    for i, item in enumerate(history):
        bg = "#0b1120" if i % 2 == 0 else "#0f172a"
        mode_pill = '<span style="background: #7f1d1d; color: #fca5a5; padding: 2px 8px; border-radius: 4px; font-size: 10px; font-weight: bold;">LIVE</span>' if item.get("mode") == "live" else '<span style="background: #0c4a6e; color: #7dd3fc; padding: 2px 8px; border-radius: 4px; font-size: 10px; font-weight: bold;">VOD</span>'

        rows_html += f"""
        <tr style="background: {bg}; border-bottom: 1px solid #1e293b;">
            <td style="padding: 10px 14px; font-size: 12px; color: #64748b; font-family: monospace;">{item.get('timestamp', '-')}</td>
            <td style="padding: 10px 14px; text-align: center;">{mode_pill}</td>
            <td style="padding: 10px 14px; font-size: 13px; font-weight: 600; color: #f8fafc;">{item.get('title', 'Kick Stream')}</td>
            <td style="padding: 10px 14px; font-size: 12px; text-align: center; font-weight: 600; color: #cbd5e1; font-family: monospace;">{item.get('file_size_mb', 0)} MB</td>
            <td style="padding: 10px 14px; text-align: center;">
                <a href="{item.get('ia_url')}" target="_blank" style="background: #065f46; color: #6ee7b7; text-decoration: none; padding: 4px 10px; border-radius: 4px; font-size: 11px; font-weight: 600; display: inline-block;">
                    ↗ Archive.org
                </a>
            </td>
        </tr>
        """

    return f"""
    <div style="overflow-x: auto; border-radius: 8px; border: 1px solid #1e293b;">
        <table style="width: 100%; border-collapse: collapse; text-align: left;">
            <thead>
                <tr style="background: #0f172a; color: #94a3b8; font-size: 11px; text-transform: uppercase; letter-spacing: 0.5px; border-bottom: 1px solid #1e293b;">
                    <th style="padding: 10px 14px;">Waktu</th>
                    <th style="padding: 10px 14px; text-align: center;">Mode</th>
                    <th style="padding: 10px 14px;">Judul Rekaman</th>
                    <th style="padding: 10px 14px; text-align: center;">Ukuran</th>
                    <th style="padding: 10px 14px; text-align: center;">Tautan</th>
                </tr>
            </thead>
            <tbody>
                {rows_html}
            </tbody>
        </table>
    </div>
    """

def handle_clean_storage() -> str:
    """Mengosongkan folder download lokal untuk membebaskan ruang disk."""
    deleted, cleaned_mb = clear_downloads_folder(SAVE_FOLDER)
    if deleted > 0:
        return f"Berhasil menghapus {deleted} file sementara ({cleaned_mb} MB dibebaskan)."
    return "Storage sudah bersih. Tidak ada file sementara yang ditemukan."

# State penampung data VOD hasil fetch
cached_channel_vods = []

def fetch_and_render_vod_modal(channel_url: str):
    """Mengambil daftar VOD channel dan merender visual card interaktif lengkap dengan thumbnail, tag, dan checkbox."""
    global cached_channel_vods
    channel_name = channel_url.strip("/").split("/")[-1].split("?")[0] if channel_url else "rezaauditore"
    vods = get_channel_vod_list(channel_name)
    cached_channel_vods = vods

    if not vods:
        return (
            gr.update(visible=True),
            gr.update(value="<div style='padding:20px; color:#ef4444;'>⚠️ Gagal memuat VOD dari channel.</div>"),
            gr.update(choices=[], value=[]),
            "⚠️ Tidak dapat memuat video channel."
        )

    cards_html = "<div class='vod-grid-cards' style='display:flex; flex-direction:column; gap:10px; max-height:450px; overflow-y:auto; padding-right:6px;'>"
    choices_list = []

    for v in vods:
        sub_tag = "⭐ SUB-ONLY" if v["is_sub_only"] else "🔓 PUBLIK"
        tag_color = "#fca5a5" if v["is_sub_only"] else "#86efac"
        tag_bg = "#7f1d1d" if v["is_sub_only"] else "#14532d"
        thumb = v.get("thumbnail_url") or "https://kick.com/favicon.ico"
        url = v["vod_url"]
        title = v["title"]
        dur = v["duration_str"]
        tgl = v["created_at"]

        # Label singkat untuk checkbox selector asli
        label_text = f"[{sub_tag}] {title[:40]}... ({dur} | {tgl})"
        choices_list.append((label_text, url))

        cards_html += f"""
        <div style="display:flex; align-items:center; gap:12px; background:#0b1120; border:1px solid #1e293b; border-radius:8px; padding:8px 12px;">
            <img src="{thumb}" style="width:110px; height:62px; object-fit:cover; border-radius:6px; border:1px solid #334155; flex-shrink:0; background:#0f172a;" loading="lazy" onerror="this.src='https://kick.com/favicon.ico';" />
            <div style="display:flex; flex-direction:column; gap:4px; overflow:hidden;">
                <div style="display:flex; gap:6px; align-items:center;">
                    <span style="background:{tag_bg}; color:{tag_color}; padding:2px 6px; border-radius:4px; font-weight:700; font-size:10px;">{sub_tag}</span>
                    <span style="color:#94a3b8; font-size:11px; font-family:monospace;">⏱️ {dur}</span>
                    <span style="color:#64748b; font-size:11px;">📅 {tgl}</span>
                </div>
                <div style="font-size:13px; font-weight:600; color:#f8fafc; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;" title="{title}">{title}</div>
            </div>
        </div>
        """

    cards_html += "</div>"

    return (
        gr.update(visible=True),
        gr.update(value=cards_html),
        gr.update(choices=choices_list, value=[]),
        f"Ditemukan {len(vods)} video siap dipilih."
    )

def handle_submit_batch_queue(selected_vod_urls: list, quality: str, output_format: str):
    """Memasukkan video yang dipilih ke dalam antrean batch dan menutup modal."""
    global cached_channel_vods
    if not selected_vod_urls:
        return gr.update(visible=False), "Tidak ada video yang dipilih."

    items_to_add = []
    for url in selected_vod_urls:
        title = "Kick VOD"
        for v in cached_channel_vods:
            if v["vod_url"] == url:
                title = v["title"]
                break
        items_to_add.append({"url": url, "title": title})

    added_count = recorder.add_batch_to_queue(items_to_add, quality, output_format)
    return gr.update(visible=False), f"Berhasil menambahkan {added_count} video ke antrean (Opsi A: Download & Upload Paralel aktif)."

def check_vod_resolutions(url_input: str, current_mode: str):
    """Mengecek varian resolusi yang tersedia dari master.m3u8 VOD Kick secara otomatis."""
    try:
        if not url_input or not url_input.strip():
            return gr.update()

        url = url_input.strip()
        parsed = urlparse(url)
        hostname = (parsed.hostname or "").lower()

        # YouTube mode: pasang daftar resolusi umum
        if hostname in ("youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"):
            return gr.update(choices=["best", "1080p60", "1080p", "720p60", "720p", "480p", "360p", "worst"], value="best")

        # Jika bukan VOD Kick, kembalikan tanpa ubah
        if current_mode != "Rekam VOD":
            return gr.update()

        # Guard: hanya resolve jika URL VOD Kick lengkap (bukan parsial saat mengetik)
        is_valid_vod_url = bool(
            ".m3u8" in url.lower()
            or re.search(r"kick\.com/[^/]+/videos?/[^/?#]+", url, re.IGNORECASE)
            or re.search(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", url)
        )
        if not is_valid_vod_url:
            return gr.update()

        m3u8_url = url
        if ".m3u8" not in url:
            resolved, _ = resolve_kick_vod_m3u8(url)
            if resolved:
                m3u8_url = resolved
            else:
                return gr.update()

        variants = parse_m3u8_variants(m3u8_url)
        if variants:
            default_val = variants[1] if len(variants) > 1 and variants[0] == "best" else variants[0]
            return gr.update(choices=variants, value=default_val)
        return gr.update()
    except Exception as e:
        logger.error(f"Error pada check_vod_resolutions: {e}")
        return gr.update()

# ==========================================
# AUTO-RESUME PADA STARTUP
# ==========================================
def check_auto_resume():
    state = load_state()
    if state.get("status") == "recording":
        mode = state.get("mode", "live")
        url = state.get("url", "")
        quality = state.get("quality", "best")
        output_format = state.get("output_format", "mp4")

        if url:
            logger.info("=== AUTO-RESUME SYSTEM ===")
            logger.info(f"Mendeteksi proses terputus sebelumnya. Mencoba melanjutkan: mode={mode}, url={url}, quality={quality}, format={output_format}")
            success = recorder.start(mode, url, quality, output_format)
            if success:
                logger.info("Auto-resume berhasil dijalankan di latar belakang.")
            else:
                logger.error("Auto-resume gagal dijalankan.")
        else:
            logger.warning("Data state valid tetapi URL kosong. Auto-resume dibatalkan.")

# Jalankan pengecekan auto-resume di thread terpisah agar tidak memblokir server Gradio startup
threading.Thread(target=check_auto_resume, daemon=True).start()

# ==========================================
# GRADIO UI INTERFACE
# ==========================================
custom_css = """
.gradio-container {
    max-width: 1280px !important;
    margin: 0 auto !important;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif !important;
}
.header-banner {
    background: #090d16;
    border: 1px solid #1e293b;
    padding: 24px 30px;
    border-radius: 12px;
    color: #f8fafc;
    margin-bottom: 20px;
    display: flex;
    justify-content: space-between;
    align-items: center;
}
.header-left {
    display: flex;
    flex-direction: column;
    gap: 4px;
}
.header-title {
    font-size: 20px;
    font-weight: 700;
    margin: 0;
    color: #f8fafc;
    letter-spacing: -0.5px;
    display: flex;
    align-items: center;
    gap: 10px;
}
.header-desc {
    color: #94a3b8;
    font-size: 13px;
    margin: 0;
}
.header-badge {
    background: #0f172a;
    border: 1px solid #334155;
    padding: 6px 14px;
    border-radius: 6px;
    font-size: 12px;
    font-weight: 600;
    color: #38bdf8;
}
/* Styling khusus CheckboxGroup agar render Thumbnail & Metadata dalam 1 Baris Sejajar */
.vod-checkbox-group label {
    display: flex !important;
    align-items: center !important;
    gap: 14px !important;
    background: #0b1120 !important;
    border: 1px solid #1e293b !important;
    border-radius: 8px !important;
    padding: 10px 14px !important;
    margin-bottom: 8px !important;
    cursor: pointer !important;
    transition: all 0.2s ease !important;
}
.vod-checkbox-group label:hover {
    border-color: #38bdf8 !important;
    background: #0f172a !important;
}
.vod-checkbox-group input[type="checkbox"] {
    width: 18px !important;
    height: 18px !important;
    accent-color: #0284c7 !important;
    cursor: pointer !important;
    flex-shrink: 0 !important;
    margin: 0 !important;
}
.vod-card-content {
    display: flex;
    align-items: center;
    gap: 14px;
    width: 100%;
    overflow: hidden;
}
.vod-thumb {
    width: 110px;
    height: 62px;
    object-fit: cover;
    border-radius: 6px;
    border: 1px solid #334155;
    flex-shrink: 0;
    background: #0f172a;
}
.vod-meta {
    display: flex;
    flex-direction: column;
    gap: 4px;
    overflow: hidden;
    text-align: left;
}
.vod-tags {
    display: flex;
    align-items: center;
    gap: 8px;
    font-size: 11px;
}
.vod-title-text {
    font-size: 13px;
    font-weight: 600;
    color: #f8fafc;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
}
.vod-date {
    font-size: 11px;
    color: #64748b;
}
"""

with gr.Blocks(title="Reza Auditore Stream Archiver") as demo:
    gr.HTML(
        """
        <div class="header-banner">
            <div class="header-left">
                <h1 class="header-title">🎥 Reza Auditore • Kick Archiver V2</h1>
                <p class="header-desc">Automated Live Stream recorder & VOD pipeline to <strong>Internet Archive (archive.org)</strong></p>
            </div>
            <div class="header-badge">
                🎯 Target: kick.com/rezaauditore
            </div>
        </div>
        """
    )

    # Tab navigasi
    with gr.Tabs():
        # Tab utama: Kontrol Rekaman
        with gr.TabItem("🎙️ Rekaman"):
            # Indikator Status Real-time
            status_html = gr.HTML(value=refresh_status, every=3.0)

            # Dashboard Statistik
            dashboard_html = gr.HTML(value=refresh_dashboard, every=3.0)

            with gr.Row():
                with gr.Column(scale=1):
                    gr.Markdown("### ⚙️ Kontrol Rekaman")

                    # Pilihan Mode
                    with gr.Row():
                        mode_choice = gr.Radio(
                            choices=["Rekam Live", "Rekam VOD"],
                            value="Rekam Live",
                            label="Mode Rekaman (Target: kick.com/rezaauditore)",
                            scale=2
                        )
                        btn_explore_modal = gr.Button("📺 Ambil Daftar VOD Reza", variant="secondary", scale=1)

                    # Input URL (Kick atau YouTube Live)
                    url_field = gr.Textbox(
                        label="Target Stream / VOD (Kick / YouTube / .m3u8)",
                        value=DEFAULT_LIVE_CHANNEL,
                        placeholder="https://kick.com/rezaauditore atau https://youtube.com/@channel/live",
                        visible=True
                    )

                    with gr.Row():
                        # Kualitas Video
                        video_quality = gr.Dropdown(
                            choices=["1080p60", "1080p", "720p60", "720p", "480p", "best", "worst"],
                            value="480p",
                            label="Kualitas Video",
                            scale=2
                        )

                        # Format Output Video (MP4 / TS)
                        video_format = gr.Dropdown(
                            choices=["mp4", "ts"],
                            value="mp4",
                            label="Format Output",
                            info="MP4 disarankan",
                            scale=1
                        )

                    # Tombol Kontrol & Cleanup Storage
                    with gr.Row():
                        btn_start = gr.Button("🔴 Rekam Kick", variant="primary", scale=2)
                        btn_start_yt = gr.Button("▶️ Rekam YouTube Live", variant="secondary", scale=2)
                        btn_stop = gr.Button("⏹️ Hentikan", variant="stop", scale=1)
                        btn_clean_storage = gr.Button("🧹 Bersihkan", variant="secondary", scale=1)

                    control_msg = gr.Label(value="Sistem siap.", label="Respons Sistem")

                with gr.Column(scale=2):
                    gr.Markdown("### 📄 Live Logs")
                    # Textbox Log Real-time
                    log_box = gr.Textbox(
                        label="Proses Output (stdout/stderr)",
                        value=read_logs,
                        every=3.0,
                        lines=15,
                        max_lines=30
                    )

            # Event binding untuk tab rekaman
            mode_choice.change(
                fn=on_mode_change,
                inputs=[mode_choice],
                outputs=[url_field, video_quality]
            )

            # Auto-detect resolusi & 60fps saat URL VOD di-submit atau blur (bukan per karakter)
            url_field.submit(
                fn=check_vod_resolutions,
                inputs=[url_field, mode_choice],
                outputs=[video_quality]
            )
            if hasattr(url_field, "blur"):
                url_field.blur(
                    fn=check_vod_resolutions,
                    inputs=[url_field, mode_choice],
                    outputs=[video_quality]
                )

            btn_start.click(
                fn=handle_start,
                inputs=[mode_choice, url_field, video_quality, video_format],
                outputs=[control_msg]
            )

            btn_start_yt.click(
                fn=handle_start_youtube,
                inputs=[url_field, video_quality, video_format],
                outputs=[control_msg]
            )

            btn_stop.click(
                fn=handle_stop,
                outputs=[control_msg]
            )

            btn_clean_storage.click(
                fn=handle_clean_storage,
                outputs=[control_msg]
            )

            # ==========================================
            # MODAL POP-UP JELAJAH VOD CHANNEL
            # ==========================================
            with gr.Group(visible=False) as modal_explore_vod:
                gr.Markdown("---")
                gr.Markdown("### 📺 Jelajah & Pilih Video Channel Reza Auditore")
                modal_status_msg = gr.Markdown("Memuat video...")
                modal_vod_preview_html = gr.HTML(value="<div style='color:#64748b; font-size:12px;'>Memuat pratinjau...</div>")
                modal_vod_selector = gr.CheckboxGroup(
                    label="Pilih Video untuk Diunduh",
                    choices=[],
                    value=[],
                    elem_classes=["vod-checkbox-group"]
                )
                with gr.Row():
                    btn_confirm_queue = gr.Button("🚀 Masukkan ke Antrean & Download Paralel", variant="primary", scale=2)
                    btn_close_modal = gr.Button("❌ Tutup", variant="secondary", scale=1)

            btn_explore_modal.click(
                fn=fetch_and_render_vod_modal,
                inputs=[url_field],
                outputs=[modal_explore_vod, modal_vod_preview_html, modal_vod_selector, modal_status_msg]
            )

            btn_close_modal.click(
                fn=lambda: gr.update(visible=False),
                outputs=[modal_explore_vod]
            )

            btn_confirm_queue.click(
                fn=handle_submit_batch_queue,
                inputs=[modal_vod_selector, video_quality, video_format],
                outputs=[modal_explore_vod, control_msg]
            )

        # Tab kedua: Riwayat Arsip
        with gr.TabItem("📁 Riwayat Arsip"):
            gr.Markdown("### 📜 Daftar Video Terunggah ke Internet Archive")
            gr.Markdown("Daftar arsip yang berhasil diunggah secara otomatis. Klik tautan untuk memverifikasi atau menonton langsung di Archive.org.")

            history_html = gr.HTML(value=render_archive_history)
            btn_refresh_history = gr.Button("🔄 Refresh Riwayat", variant="secondary")

            btn_refresh_history.click(
                fn=render_archive_history,
                outputs=[history_html]
            )

        # Tab ketiga: Library Checker
        with gr.TabItem("📦 Library Checker"):
            gr.Markdown("### Cek Versi Library")
            gr.Markdown("Halaman ini menampilkan versi library yang terinstall dan versi terbaru dari PyPI. Klik **Update All** untuk mengupdate semua library yang sudah terinstall.")

            library_html = gr.HTML(value=check_all_packages)

            with gr.Row():
                btn_refresh_lib = gr.Button("🔄 Refresh", variant="secondary")
                btn_update_lib = gr.Button("⬆️ Update All", variant="primary")

            btn_refresh_lib.click(
                fn=lambda: check_all_packages(auto_update=False),
                outputs=[library_html]
            )

            btn_update_lib.click(
                fn=check_and_update_all,
                outputs=[library_html]
            )

if __name__ == "__main__":
    # HF Spaces membutuhkan binding host 0.0.0.0 dan port 7860
    # Parameter theme dan css diteruskan ke launch() sesuai standar Gradio modern
    launch_kwargs = {
        "server_name": "0.0.0.0",
        "server_port": 7860,
        "css": custom_css,
        "theme": gr.themes.Soft(primary_hue="emerald", secondary_hue="indigo", neutral_hue="slate")
    }

    # Jika APP_PIN diisi di Hugging Face Secrets / env vars, aktifkan proteksi login
    if APP_PIN:
        launch_kwargs["auth"] = (APP_USER, APP_PIN)
        launch_kwargs["auth_message"] = "🔒 Masukkan Kredensial untuk Mengakses Kick Stream Archiver"
        logger.info(f"Proteksi autentikasi aktif untuk user '{APP_USER}'.")

    demo.queue().launch(**launch_kwargs)
