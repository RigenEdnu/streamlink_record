import os
import sys
import time
import logging
from logging.handlers import RotatingFileHandler
import threading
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
    """Membaca baris log penting (aktivitas sistem, perekaman, upload, dan error) dan mengabaikan spam segmen per detik."""
    if not os.path.exists(log_file):
        return "Log belum tersedia..."

    # Kata kunci spam yang tidak perlu ditampilkan ke user UI
    spam_patterns = [
        "Writing stream to output",
        "segment",
        "Opening stream:",
        "Streamlink] [",
        "Starting playback",
        "Reloading playlist",
        "Available streams:"
    ]

    try:
        filtered_lines = []
        with open(log_file, "r", encoding="utf-8") as f:
            for line in f:
                # Lewati baris spam / chunk streamlink yang berulang-ulang
                if any(p in line for p in spam_patterns):
                    continue
                filtered_lines.append(line)

        # Ambil 60 baris log aktivitas penting terakhir
        return "".join(filtered_lines[-60:]) if filtered_lines else "Belum ada aktivitas tercatat..."
    except Exception as e:
        return f"Gagal membaca log: {e}"

def refresh_status() -> str:
    """Menampilkan status sistem dengan visualisasi modern, badge status beranimasi, dan warna elegan."""
    status = recorder.get_status()

    # Tentukan badge warna dan icon
    if "Merekam" in status:
        bg_gradient = "linear-gradient(135deg, #ff416c, #ff4b2b)"
        icon = "🔴"
        dot_anim = "animation: pulse 1.5s infinite;"
    elif "Mengunggah" in status:
        bg_gradient = "linear-gradient(135deg, #2193b0, #6dd5ed)"
        icon = "☁️"
        dot_anim = "animation: spin 2s linear infinite;"
    elif "Remuxing" in status:
        bg_gradient = "linear-gradient(135deg, #8e2de2, #4a00e0)"
        icon = "⚡"
        dot_anim = ""
    elif status == "Sukses":
        bg_gradient = "linear-gradient(135deg, #11998e, #38ef7d)"
        icon = "✅"
        dot_anim = ""
    elif status == "Error":
        bg_gradient = "linear-gradient(135deg, #eb3349, #f45c43)"
        icon = "⚠️"
        dot_anim = ""
    else:
        bg_gradient = "linear-gradient(135deg, #4b6cb7, #182848)"
        icon = "💤"
        dot_anim = ""

    return f"""
    <style>
        @keyframes pulse {{
            0% {{ opacity: 1; transform: scale(1); }}
            50% {{ opacity: 0.4; transform: scale(0.9); }}
            100% {{ opacity: 1; transform: scale(1); }}
        }}
    </style>
    <div style="background: {bg_gradient}; border-radius: 12px; padding: 14px 20px; color: white; display: flex; justify-content: space-between; align-items: center; box-shadow: 0 4px 15px rgba(0,0,0,0.12); margin-bottom: 12px; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;">
        <div style="display: flex; align-items: center; gap: 12px;">
            <span style="font-size: 20px; {dot_anim}">{icon}</span>
            <div>
                <div style="font-size: 11px; text-transform: uppercase; letter-spacing: 1.5px; opacity: 0.85; font-weight: 600;">Status Operasi</div>
                <div style="font-size: 18px; font-weight: 700; margin-top: 2px;">{status}</div>
            </div>
        </div>
        <div style="font-size: 12px; background: rgba(255,255,255,0.2); padding: 4px 12px; border-radius: 20px; backdrop-filter: blur(4px); font-weight: 500;">
            Live Streamlink V2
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
    """Menampilkan dashboard statistik dengan visual modern cards, progress bar dinamis, dan storage meter."""
    stats = recorder.get_statistics()
    duration = format_duration(stats["duration_seconds"])
    bitrate_display = f"{stats.get('bitrate_kbps', 0):.0f} kbps" if stats.get("bitrate_kbps") else "Standby"
    speed_display = f"{stats.get('speed_mbps', 0):.2f} MB/s" if stats.get("speed_mbps") else "-"

    mode_badge = ""
    if stats["mode"] != "-":
        m_color = "#e74c3c" if stats["mode"] == "live" else "#3498db"
        m_icon = "🔴" if stats["mode"] == "live" else "📹"
        mode_badge = f'<span style="background: {m_color}; color: white; padding: 3px 10px; border-radius: 20px; font-size: 11px; font-weight: 700; margin-left: 10px; letter-spacing: 0.5px;">{m_icon} {stats["mode"].upper()}</span>'

    # Progress bar animatif saat proses aktif
    progress_html = ""
    if stats["is_recording"]:
        status_label = "Merekam & Mengunduh Stream" if stats["mode"] == "live" else "Mengunduh Berkas VOD"
        progress_html = f"""
        <div style="margin-top: 15px; padding: 12px 14px; background: #f0fdf4; border: 1px solid #bbf7d0; border-radius: 8px;">
            <div style="display: flex; justify-content: space-between; font-size: 12px; font-weight: 600; color: #166534; margin-bottom: 6px;">
                <span>🚀 {status_label}...</span>
                <span>Speed: {speed_display}</span>
            </div>
            <div style="width: 100%; background-color: #dcfce7; border-radius: 6px; height: 8px; overflow: hidden;">
                <div style="width: 100%; height: 100%; background: linear-gradient(90deg, #10b981 0%, #059669 50%, #10b981 100%); background-size: 200% 100%; animation: moveGradient 1.5s linear infinite;"></div>
            </div>
        </div>
        """

    # Storage Bar Meter
    disk_pct = stats.get("disk_used_pct", 0)
    disk_free = stats.get("disk_free_gb", 0)
    disk_total = stats.get("disk_total_gb", 0)
    disk_color = "#10b981" if disk_pct < 80 else ("#f59e0b" if disk_pct < 90 else "#ef4444")

    return f"""
    <style>
        @keyframes moveGradient {{
            0% {{ background-position: 100% 0; }}
            100% {{ background-position: -100% 0; }}
        }}
    </style>
    <div style="background: #ffffff; border: 1px solid #e2e8f0; border-radius: 14px; padding: 20px; box-shadow: 0 4px 20px rgba(0,0,0,0.04); margin-bottom: 20px; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;">
        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 18px; border-bottom: 1px solid #f1f5f9; padding-bottom: 12px;">
            <div style="display: flex; align-items: center;">
                <h3 style="margin: 0; color: #1e293b; font-size: 16px; font-weight: 700;">📊 Metrics Realtime</h3>
                {mode_badge}
            </div>
            <div style="font-size: 12px; color: #64748b; display: flex; align-items: center; gap: 6px;">
                <span style="height: 8px; width: 8px; background-color: #10b981; border-radius: 50%; display: inline-block;"></span>
                <span>Active Monitor</span>
            </div>
        </div>

        <div style="display: grid; grid-template-columns: repeat(4, 1fr); gap: 14px;">
            <!-- Durasi -->
            <div style="background: #f8fafc; border: 1px solid #edf2f7; padding: 14px; border-radius: 10px; text-align: center;">
                <div style="font-size: 11px; color: #64748b; font-weight: 600; text-transform: uppercase; letter-spacing: 0.8px;">⏱️ Durasi Rekam</div>
                <div style="font-size: 22px; font-weight: 800; color: #0f172a; margin-top: 6px;">{duration}</div>
            </div>

            <!-- Ukuran File -->
            <div style="background: #f8fafc; border: 1px solid #edf2f7; padding: 14px; border-radius: 10px; text-align: center;">
                <div style="font-size: 11px; color: #64748b; font-weight: 600; text-transform: uppercase; letter-spacing: 0.8px;">💾 Ukuran Berkas</div>
                <div style="font-size: 22px; font-weight: 800; color: #0f172a; margin-top: 6px;">{stats["file_size_mb"]:.1f} <span style="font-size: 13px; font-weight: 600; color: #64748b;">MB</span></div>
            </div>

            <!-- Bitrate & Kecepatan -->
            <div style="background: #f8fafc; border: 1px solid #edf2f7; padding: 14px; border-radius: 10px; text-align: center;">
                <div style="font-size: 11px; color: #64748b; font-weight: 600; text-transform: uppercase; letter-spacing: 0.8px;">⚡ Sinyal & Bitrate</div>
                <div style="font-size: 22px; font-weight: 800; color: #0f172a; margin-top: 6px;">{bitrate_display}</div>
            </div>

            <!-- Sesi Selesai -->
            <div style="background: #f8fafc; border: 1px solid #edf2f7; padding: 14px; border-radius: 10px; text-align: center;">
                <div style="font-size: 11px; color: #64748b; font-weight: 600; text-transform: uppercase; letter-spacing: 0.8px;">🎯 Sesi Hari Ini</div>
                <div style="font-size: 22px; font-weight: 800; color: #0f172a; margin-top: 6px;">{stats["sessions_today"]}</div>
            </div>
        </div>

        {progress_html}

        <div style="margin-top: 16px; padding-top: 14px; border-top: 1px solid #f1f5f9; display: grid; grid-template-columns: 1fr 1fr; gap: 15px; font-size: 13px; color: #475569;">
            <div>
                🎬 <strong>Kualitas:</strong> <span style="color: #0f172a; font-weight: 600;">{stats["quality"]}</span> | 📤 <strong>Total Upload:</strong> <span style="color: #0f172a; font-weight: 600;">{stats["total_uploaded_mb"]:.1f} MB</span>
            </div>
            <div>
                <div style="display: flex; justify-content: space-between; font-size: 12px; margin-bottom: 4px;">
                    <span>💽 <strong>Disk Storage:</strong> {disk_free} GB Free / {disk_total} GB</span>
                    <span>{disk_pct}%</span>
                </div>
                <div style="width: 100%; background-color: #e2e8f0; border-radius: 4px; height: 6px; overflow: hidden;">
                    <div style="width: {disk_pct}%; background-color: {disk_color}; height: 100%;"></div>
                </div>
            </div>
        </div>
    </div>
    """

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
    """Menyesuaikan visibilitas input URL dan nilai kualitas default secara dinamis."""
    if mode_ui == "Rekam Live":
        return (
            gr.update(label="URL Channel Kick", placeholder="Masukkan tautan Channel Kick (contoh: https://kick.com/rezaauditore)...", value=DEFAULT_LIVE_CHANNEL),
            gr.update(choices=["1080p60", "1080p", "720p60", "720p", "480p", "best", "worst"], value="480p")
        )
    else:
        return (
            gr.update(label="URL VOD Kick / .m3u8", placeholder="Masukkan tautan VOD Kick (contoh: https://kick.com/rezaauditore/videos/uuid)...", value=""),
            gr.update(choices=["best", "1080p60", "1080p", "720p60", "720p", "480p", "worst"], value="best")
        )

def render_archive_history() -> str:
    """Menampilkan tabel riwayat arsip yang telah berhasil diunggah ke Internet Archive."""
    history = get_archive_history()
    if not history:
        return """
        <div style="text-align: center; padding: 30px; color: #64748b; background: #f8fafc; border-radius: 10px; border: 1px dashed #cbd5e1;">
            <div style="font-size: 28px; margin-bottom: 6px;">📂</div>
            <div style="font-weight: 600;">Belum Ada Riwayat Arsip</div>
            <div style="font-size: 12px; margin-top: 4px;">Video yang berhasil diunggah akan otomatis muncul di sini.</div>
        </div>
        """

    rows_html = ""
    for i, item in enumerate(history):
        bg = "#ffffff" if i % 2 == 0 else "#f8fafc"
        mode_pill = '<span style="background: #e74c3c; color: white; padding: 2px 8px; border-radius: 4px; font-size: 11px; font-weight: bold;">LIVE</span>' if item.get("mode") == "live" else '<span style="background: #3498db; color: white; padding: 2px 8px; border-radius: 4px; font-size: 11px; font-weight: bold;">VOD</span>'

        rows_html += f"""
        <tr style="background: {bg}; border-bottom: 1px solid #f1f5f9;">
            <td style="padding: 12px 14px; font-size: 13px; color: #64748b;">{item.get('timestamp', '-')}</td>
            <td style="padding: 12px 14px; text-align: center;">{mode_pill}</td>
            <td style="padding: 12px 14px; font-size: 13.5px; font-weight: 600; color: #1e293b;">{item.get('title', 'Kick Stream')}</td>
            <td style="padding: 12px 14px; font-size: 13px; text-align: center; font-weight: 600; color: #0f172a;">{item.get('file_size_mb', 0)} MB</td>
            <td style="padding: 12px 14px; text-align: center;">
                <a href="{item.get('ia_url')}" target="_blank" style="background: #10b981; color: white; text-decoration: none; padding: 6px 14px; border-radius: 6px; font-size: 12px; font-weight: 600; display: inline-block;">
                    🔗 Buka Archive.org
                </a>
            </td>
        </tr>
        """

    return f"""
    <div style="overflow-x: auto; border-radius: 10px; border: 1px solid #e2e8f0; box-shadow: 0 2px 10px rgba(0,0,0,0.02);">
        <table style="width: 100%; border-collapse: collapse; text-align: left; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;">
            <thead>
                <tr style="background: #1e293b; color: white; font-size: 12.5px; text-transform: uppercase; letter-spacing: 0.5px;">
                    <th style="padding: 12px 14px;">Waktu</th>
                    <th style="padding: 12px 14px; text-align: center;">Mode</th>
                    <th style="padding: 12px 14px;">Judul Rekaman</th>
                    <th style="padding: 12px 14px; text-align: center;">Ukuran</th>
                    <th style="padding: 12px 14px; text-align: center;">Aksi</th>
                </tr>
            </thead>
            <tbody>
                {rows_html}
            </tbody>
        </table>
    </div>
    """

def on_preset_selected(preset_name: str):
    """Mengisi otomatis link channel favorit."""
    presets = {
        "Reza Auditore (Default)": "https://kick.com/rezaauditore"
    }
    if preset_name in presets:
        return presets[preset_name]
    return gr.update()

def handle_clean_storage() -> str:
    """Mengosongkan folder download lokal untuk membebaskan ruang disk."""
    deleted, cleaned_mb = clear_downloads_folder(SAVE_FOLDER)
    if deleted > 0:
        return f"Berhasil menghapus {deleted} file sementara ({cleaned_mb} MB dibebaskan)."
    return "Storage sudah bersih. Tidak ada file sementara yang ditemukan."

# State penampung data VOD hasil fetch
cached_channel_vods = []

def fetch_and_render_vod_modal(channel_url: str):
    """Mengambil daftar VOD channel dan merender kartu visual lengkap (thumbnail, badge, durasi)."""
    global cached_channel_vods
    channel_name = channel_url.strip("/").split("/")[-1].split("?")[0] if channel_url else "rezaauditore"
    vods = get_channel_vod_list(channel_name)
    cached_channel_vods = vods

    if not vods:
        return (
            gr.update(visible=True),
            """
            <div style="text-align: center; padding: 25px; color: #64748b; background: #f8fafc; border-radius: 8px;">
                <div style="font-size: 24px;">⚠️</div>
                <div style="font-weight: 600; margin-top: 6px;">Tidak dapat memuat video channel.</div>
            </div>
            """,
            gr.update(choices=[], value=[])
        )

    cards_html = "<div style='max-height: 420px; overflow-y: auto; padding-right: 6px;'>"
    choices_list = []
    for i, v in enumerate(vods):
        sub_badge = '<span style="background: #f59e0b; color: white; padding: 2px 7px; border-radius: 4px; font-size: 10.5px; font-weight: bold;">⭐ Sub-Only</span>' if v["is_sub_only"] else '<span style="background: #10b981; color: white; padding: 2px 7px; border-radius: 4px; font-size: 10.5px; font-weight: bold;">🔓 Publik</span>'

        choice_label = f"[{i+1}] {v['title'][:45]}... ({v['duration_str']})"
        choices_list.append((choice_label, v["vod_url"]))

        cards_html += f"""
        <div style="display: flex; gap: 12px; background: #ffffff; border: 1px solid #e2e8f0; border-radius: 8px; padding: 8px; margin-bottom: 8px; align-items: center; box-shadow: 0 1px 3px rgba(0,0,0,0.03);">
            <div style="position: relative; width: 110px; height: 62px; flex-shrink: 0;">
                <img src="{v['thumbnail_url']}" style="width: 100%; height: 100%; object-fit: cover; border-radius: 5px; background: #000;" />
                <span style="position: absolute; bottom: 3px; right: 4px; background: rgba(0,0,0,0.8); color: white; font-size: 10px; font-weight: 700; padding: 1px 4px; border-radius: 3px;">
                    {v['duration_str']}
                </span>
            </div>
            <div style="flex: 1; min-width: 0;">
                <div style="display: flex; gap: 6px; align-items: center; margin-bottom: 2px;">
                    <span style="font-size: 11px; font-weight: 800; color: #475569;">#{i+1}</span>
                    {sub_badge}
                    <span style="font-size: 11px; color: #94a3b8;">• {v['created_at']}</span>
                </div>
                <div style="font-size: 13px; font-weight: 600; color: #1e293b; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;">
                    {v['title']}
                </div>
            </div>
        </div>
        """
    cards_html += "</div>"

    return (
        gr.update(visible=True),
        cards_html,
        gr.update(choices=choices_list, value=[])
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
    if current_mode != "Rekam VOD" or not url_input.strip():
        return gr.update()

    url = url_input.strip()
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
    max-width: 1200px !important;
    margin: 0 auto !important;
}
.header-banner {
    background: linear-gradient(135deg, #1e293b 0%, #0f172a 100%);
    padding: 24px 28px;
    border-radius: 14px;
    color: white;
    margin-bottom: 20px;
    box-shadow: 0 4px 20px rgba(0,0,0,0.08);
}
.header-title {
    font-size: 24px;
    font-weight: 800;
    margin: 0 0 6px 0;
    color: #ffffff;
    display: flex;
    align-items: center;
    gap: 10px;
}
.header-desc {
    color: #94a3b8;
    font-size: 13.5px;
    margin: 0;
    line-height: 1.5;
}
"""

with gr.Blocks(title="Kick Stream & VOD Archiver") as demo:
    gr.HTML(
        """
        <div class="header-banner">
            <h1 class="header-title">🎥 Kick Stream & VOD Archiver V2</h1>
            <p class="header-desc">Automated system for recording live streams and downloading VODs from <strong>Kick.com</strong> directly into <strong>Internet Archive (archive.org)</strong> in pristine quality.</p>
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

                    # Pilihan Mode & Preset Channel Favorit
                    with gr.Row():
                        mode_choice = gr.Radio(
                            choices=["Rekam Live", "Rekam VOD"],
                            value="Rekam Live",
                            label="Mode Rekaman",
                            scale=1
                        )
                        channel_preset = gr.Dropdown(
                            choices=["Pilih Preset...", "Reza Auditore (Default)"],
                            value="Pilih Preset...",
                            label="⭐ Quick Channel",
                            scale=1
                        )
                        btn_explore_modal = gr.Button("🔍 Jelajah VOD", variant="secondary", scale=1)

                    # Input URL
                    url_field = gr.Textbox(
                        label="URL Channel Kick",
                        placeholder="Masukkan tautan Channel Kick (contoh: https://kick.com/rezaauditore)...",
                        value=DEFAULT_LIVE_CHANNEL,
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
                        btn_start = gr.Button("Mulai Merekam", variant="primary", scale=2)
                        btn_stop = gr.Button("Hentikan Rekaman", variant="stop", scale=1)
                        btn_clean_storage = gr.Button("🧹 Bersihkan Storage", variant="secondary", scale=1)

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
            channel_preset.change(
                fn=on_preset_selected,
                inputs=[channel_preset],
                outputs=[url_field]
            )

            mode_choice.change(
                fn=on_mode_change,
                inputs=[mode_choice],
                outputs=[url_field, video_quality]
            )

            # Auto-detect resolusi & 60fps saat URL VOD diinput / di-paste
            url_field.change(
                fn=check_vod_resolutions,
                inputs=[url_field, mode_choice],
                outputs=[video_quality]
            )

            btn_start.click(
                fn=handle_start,
                inputs=[mode_choice, url_field, video_quality, video_format],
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
                gr.Markdown("### 📺 Jelajah Video Channel Kick (Daftar Video & Pilihan Batch)")
                modal_cards_display = gr.HTML()
                modal_vod_selector = gr.CheckboxGroup(
                    label="Centang Video yang Ingin Diunduh",
                    choices=[],
                    value=[]
                )
                with gr.Row():
                    btn_confirm_queue = gr.Button("🚀 Masukkan ke Antrean & Download Paralel", variant="primary", scale=2)
                    btn_close_modal = gr.Button("❌ Tutup", variant="secondary", scale=1)

            btn_explore_modal.click(
                fn=fetch_and_render_vod_modal,
                inputs=[url_field],
                outputs=[modal_explore_vod, modal_cards_display, modal_vod_selector]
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
    demo.queue().launch(
        server_name="0.0.0.0",
        server_port=7860,
        css=custom_css,
        theme=gr.themes.Soft(primary_hue="emerald", secondary_hue="indigo", neutral_hue="slate")
    )
