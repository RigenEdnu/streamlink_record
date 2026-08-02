import os
import sys
import time
import logging
import threading
import gradio as gr

# Setup logging ke console dan berkas app.log
log_file = "app.log"
if os.path.exists(log_file):
    try:
        os.remove(log_file)
    except OSError:
        pass

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.FileHandler(log_file, encoding="utf-8"),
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

# Inisialisasi Perekam dengan konfigurasi dari environment
recorder = RecorderManager(save_folder=SAVE_FOLDER, check_interval=CHECK_INTERVAL)

if not IA_ACCESS_KEY or not IA_SECRET_KEY:
    logger.warning("IA_ACCESS_KEY dan/atau IA_SECRET_KEY belum diisi di environment variables.")

def read_logs() -> str:
    """Membaca 100 baris terakhir dari berkas log."""
    if os.path.exists(log_file):
        try:
            with open(log_file, "r", encoding="utf-8") as f:
                lines = f.readlines()
                return "".join(lines[-100:])
        except Exception as e:
            return f"Gagal membaca log: {e}"
    return "Log belum tersedia..."

def refresh_status() -> str:
    """Menampilkan status sistem dengan visualisasi HTML berwarna."""
    status = recorder.get_status()
    color = "var(--body-text-color)"

    if "Merekam" in status:
        color = "#e67e22"  # Orange
    elif "Mengunggah" in status:
        color = "#3498db"  # Blue
    elif status == "Sukses":
        color = "#2ecc71"  # Green
    elif status == "Error":
        color = "#e74c3c"  # Red

    return f"""
    <div style="padding: 10px; border-radius: 8px; border: 1px solid {color}; background-color: rgba(0,0,0,0.05); text-align: center;">
        <h3 style="margin: 0; font-family: sans-serif;">Status Sistem: <span style="color: {color}; font-weight: bold;">{status}</span></h3>
    </div>
    """

def format_duration(seconds: int) -> str:
    """Format durasi dari detik ke format HH:MM:SS."""
    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    secs = seconds % 60
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"

def refresh_dashboard() -> str:
    """Menampilkan dashboard statistik dengan visualisasi HTML."""
    stats = recorder.get_statistics()

    # Warna berdasarkan status
    if stats["is_recording"]:
        border_color = "#e67e22"  # Orange
        bg_color = "rgba(230, 126, 34, 0.1)"
    else:
        border_color = "#2ecc71"  # Green
        bg_color = "rgba(46, 204, 113, 0.1)"

    # Format durasi
    duration = format_duration(stats["duration_seconds"])

    # Bitrate display
    bitrate_display = f"{stats.get('bitrate_kbps', 0):.0f} kbps" if stats.get("bitrate_kbps") else "-"

    # Mode badge
    mode_badge = ""
    if stats["mode"] != "-":
        mode_color = "#9b59b6" if stats["mode"] == "live" else "#3498db"
        mode_label = "🔴 LIVE" if stats["mode"] == "live" else "📹 VOD"
        mode_badge = f'<span style="background: {mode_color}; color: white; padding: 2px 8px; border-radius: 4px; font-size: 12px; margin-left: 8px;">{mode_label}</span>'

    html = f"""
    <div style="padding: 15px; border-radius: 12px; border: 2px solid {border_color}; background: {bg_color}; font-family: 'Segoe UI', sans-serif;">
        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 15px;">
            <h3 style="margin: 0; color: #2c3e50;">📊 Statistik Perekaman{mode_badge}</h3>
            <span style="font-size: 12px; color: #7f8c8d;">Live Update</span>
        </div>

        <div style="display: grid; grid-template-columns: repeat(4, 1fr); gap: 15px;">
            <!-- Duration -->
            <div style="background: white; padding: 12px; border-radius: 8px; text-align: center; box-shadow: 0 2px 4px rgba(0,0,0,0.1);">
                <div style="font-size: 11px; color: #7f8c8d; text-transform: uppercase; letter-spacing: 1px;">Durasi</div>
                <div style="font-size: 24px; font-weight: bold; color: #2c3e50; margin-top: 5px;">{duration}</div>
            </div>

            <!-- File Size -->
            <div style="background: white; padding: 12px; border-radius: 8px; text-align: center; box-shadow: 0 2px 4px rgba(0,0,0,0.1);">
                <div style="font-size: 11px; color: #7f8c8d; text-transform: uppercase; letter-spacing: 1px;">Ukuran File</div>
                <div style="font-size: 24px; font-weight: bold; color: #2c3e50; margin-top: 5px;">{stats["file_size_mb"]:.1f} <span style="font-size: 14px;">MB</span></div>
            </div>

            <!-- Bitrate -->
            <div style="background: white; padding: 12px; border-radius: 8px; text-align: center; box-shadow: 0 2px 4px rgba(0,0,0,0.1);">
                <div style="font-size: 11px; color: #7f8c8d; text-transform: uppercase; letter-spacing: 1px;">Bitrate</div>
                <div style="font-size: 24px; font-weight: bold; color: #2c3e50; margin-top: 5px;">{bitrate_display}</div>
            </div>

            <!-- Sessions Today -->
            <div style="background: white; padding: 12px; border-radius: 8px; text-align: center; box-shadow: 0 2px 4px rgba(0,0,0,0.1);">
                <div style="font-size: 11px; color: #7f8c8d; text-transform: uppercase; letter-spacing: 1px;">Sesi Hari Ini</div>
                <div style="font-size: 24px; font-weight: bold; color: #2c3e50; margin-top: 5px;">{stats["sessions_today"]}</div>
            </div>
        </div>

        <!-- Additional Info -->
        <div style="margin-top: 15px; padding-top: 15px; border-top: 1px solid rgba(0,0,0,0.1);">
            <div style="display: flex; justify-content: space-between; color: #7f8c8d; font-size: 13px;">
                <div>🎬 <strong>Kualitas:</strong> {stats["quality"]}</div>
                <div>📤 <strong>Total Upload:</strong> {stats["total_uploaded_mb"]:.1f} MB</div>
            </div>
        </div>
    </div>
    """
    return html

def handle_start(mode_ui: str, url_input: str, quality: str) -> str:
    """Membuka alur perekaman dari trigger UI."""
    mode = "live" if mode_ui == "Rekam Live" else "vod"
    
    target_url = url_input.strip()
    if not target_url:
        if mode == "live":
            target_url = DEFAULT_LIVE_CHANNEL
        else:
            logger.error("Mulai rekaman gagal: URL VOD wajib diisi.")
            return "Gagal: URL VOD wajib diisi!"
            
    success = recorder.start(mode, target_url, quality)
    if success:
        logger.info(f"Perekaman dimulai via UI: mode={mode}, url={target_url}, kualitas={quality}")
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
        return gr.update(label="URL Channel Kick", placeholder="Masukkan tautan Channel Kick (contoh: https://kick.com/rezaauditore)...", value=DEFAULT_LIVE_CHANNEL), gr.update(value="480p")
    else:
        return gr.update(label="URL VOD", placeholder="Masukkan tautan VOD dari platform mana saja (Kick, Twitch, YouTube, dll)...", value=""), gr.update(value="1080p60")

# ==========================================
# AUTO-RESUME PADA STARTUP
# ==========================================
def check_auto_resume():
    state = load_state()
    if state.get("status") == "recording":
        mode = state.get("mode", "live")
        url = state.get("url", "")
        quality = state.get("quality", "best")
        
        if url:
            logger.info("=== AUTO-RESUME SYSTEM ===")
            logger.info(f"Mendeteksi proses terputus sebelumnya. Mencoba melanjutkan: mode={mode}, url={url}, quality={quality}")
            success = recorder.start(mode, url, quality)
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
with gr.Blocks(title="Kick Stream & VOD Archiver", theme=gr.themes.Soft(primary_hue="red", secondary_hue="amber", neutral_hue="slate")) as demo:
    gr.Markdown(
        """
        # 🎥 Kick Stream & VOD Archiver V2
        Aplikasi web otomatis untuk merekam siaran langsung dari **Kick.com** atau mengunduh VOD dari berbagai platform (Kick, Twitch, YouTube, dll) dan mengunggahnya secara permanen ke **Internet Archive (archive.org)**.
        """
    )

    # Tab navigasi
    with gr.Tabs():
        # Tab utama: Kontrol Rekaman
        with gr.TabItem("🎙️ Rekaman"):
            # Indikator Status Real-time
            status_html = gr.HTML(value=refresh_status, every=1.0)

            # Dashboard Statistik
            dashboard_html = gr.HTML(value=refresh_dashboard, every=1.0)

            with gr.Row():
                with gr.Column(scale=1):
                    gr.Markdown("### ⚙️ Kontrol Rekaman")

                    # Pilihan Mode
                    mode_choice = gr.Radio(
                        choices=["Rekam Live", "Rekam VOD"],
                        value="Rekam Live",
                        label="Mode Rekaman"
                    )

                    # Input URL
                    url_field = gr.Textbox(
                        label="URL Channel Kick",
                        placeholder="Masukkan tautan Channel Kick (contoh: https://kick.com/rezaauditore)...",
                        value=DEFAULT_LIVE_CHANNEL,
                        visible=True
                    )

                    # Kualitas Video
                    video_quality = gr.Dropdown(
                        choices=["1080p60", "1080p", "720p60", "720p", "480p", "best", "worst"],
                        value="480p",
                        label="Kualitas Video"
                    )

                    # Tombol Kontrol
                    with gr.Row():
                        btn_start = gr.Button("Mulai Merekam", variant="primary")
                        btn_stop = gr.Button("Hentikan Rekaman", variant="stop")

                    control_msg = gr.Label(value="Sistem siap.", label="Respons Sistem")

                with gr.Column(scale=1.5):
                    gr.Markdown("### 📄 Live Logs")
                    # Textbox Log Real-time
                    log_box = gr.Textbox(
                        label="Proses Output (stdout/stderr)",
                        value=read_logs,
                        every=1.0,
                        lines=15,
                        max_lines=30
                    )

            # Event binding untuk tab rekaman
            mode_choice.change(
                fn=on_mode_change,
                inputs=[mode_choice],
                outputs=[url_field, video_quality]
            )

            btn_start.click(
                fn=handle_start,
                inputs=[mode_choice, url_field, video_quality],
                outputs=[control_msg]
            )

            btn_stop.click(
                fn=handle_stop,
                outputs=[control_msg]
            )

        # Tab kedua: Library Checker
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
    demo.queue().launch(server_name="0.0.0.0", server_port=7860)
