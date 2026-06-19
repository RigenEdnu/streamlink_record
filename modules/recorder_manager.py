import os
import sys
import time
import subprocess
import threading
import logging
from modules.state_manager import save_state, clear_state
from modules.uploader import upload_to_ia

logger = logging.getLogger("Archiver.Recorder")

class RecorderManager:
    _instance = None
    _lock = threading.Lock()

    def __new__(cls, *args, **kwargs):
        with cls._lock:
            if not cls._instance:
                cls._instance = super(RecorderManager, cls).__new__(cls)
                cls._instance._initialized = False
            return cls._instance

    def __init__(self, save_folder="hasil_rekaman", check_interval=60):
        if self._initialized:
            return
        self.save_folder = save_folder
        self.check_interval = check_interval
        
        self.status = "Idle"
        self.active_mode = None
        self.active_url = None
        self.active_quality = None
        
        self.active_process = None
        self.active_thread = None
        self.stop_event = threading.Event()
        
        # Setup direktori
        if not os.path.exists(self.save_folder):
            os.makedirs(self.save_folder)
            
        self._initialized = True

    def get_status(self) -> str:
        return self.status

    def is_active(self) -> bool:
        return self.active_thread is not None and self.active_thread.is_alive()

    def start(self, mode: str, url: str, quality: str) -> bool:
        """
        Memulai proses perekaman di latar belakang (Live atau VOD).
        """
        with self._lock:
            if self.is_active():
                logger.warning("Proses perekaman sudah berjalan.")
                return False

            if not url or not url.strip():
                logger.error("URL target tidak boleh kosong.")
                self.status = "Error"
                return False

            self.active_mode = mode
            self.active_url = url.strip()
            self.active_quality = quality.strip()
            self.stop_event.clear()
            
            # Update status awal
            if mode == "live":
                self.status = "Merekam Live..."
            else:
                self.status = "Merekam VOD..."

            # Simpan state ke berkas untuk persistence
            save_state(self.active_mode, self.active_url, self.active_quality, "recording")

            # Jalankan background thread
            self.active_thread = threading.Thread(
                target=self._run_recording_loop,
                daemon=True
            )
            self.active_thread.start()
            logger.info(f"Background thread dimulai untuk mode={mode}, url={url}, quality={quality}")
            return True

    def stop(self) -> bool:
        """
        Menghentikan proses perekaman secara paksa.
        """
        with self._lock:
            if not self.is_active():
                logger.warning("Tidak ada proses aktif yang berjalan untuk dihentikan.")
                self.status = "Idle"
                clear_state()
                return False

            logger.info("Menghentikan proses perekaman atas permintaan pengguna...")
            self.stop_event.set()
            
            # Hentikan subprocess streamlink
            if self.active_process:
                try:
                    logger.info("Mengirim sinyal terminasi ke subprocess streamlink...")
                    self.active_process.terminate()
                    # Tunggu sebentar
                    self.active_process.wait(timeout=5)
                    logger.info("Subprocess streamlink berhasil dihentikan.")
                except subprocess.TimeoutExpired:
                    logger.warning("Subprocess tidak merespons terminasi. Mematikan paksa...")
                    self.active_process.kill()
                except Exception as e:
                    logger.error(f"Error saat menghentikan subprocess: {e}")
                finally:
                    self.active_process = None

            # Tunggu thread selesai
            if self.active_thread:
                self.active_thread.join(timeout=5)
                self.active_thread = None

            self.status = "Idle"
            clear_state()
            logger.info("Proses perekaman berhasil dihentikan sepenuhnya.")
            return True

    def _run_recording_loop(self):
        """
        Logika eksekusi utama thread perekaman.
        """
        try:
            if self.active_mode == "live":
                self._recording_live_loop()
            elif self.active_mode == "vod":
                self._recording_vod_one_shot()
        except Exception as e:
            logger.error(f"Kesalahan fatal pada thread perekaman: {e}")
            self.status = "Error"
            save_state(self.active_mode, self.active_url, self.active_quality, "error")

    def _recording_live_loop(self):
        logger.info(f"Memulai loop pemantauan Live Stream untuk channel: {self.active_url}")
        
        while not self.stop_event.is_set():
            timestamp = time.strftime("%Y%m%d_%H%M%S")
            # Mengambil nama channel untuk nama file yang rapi
            channel_name = self.active_url.strip("/").split("/")[-1].split("?")[0]
            video_file = os.path.join(self.save_folder, f"{channel_name}_live_{timestamp}.ts")

            cmd = [
                sys.executable, "-m", "streamlink",
                self.active_url,
                self.active_quality,
                "-o", video_file,
                "--retry-streams", "30"
            ]

            logger.info(f"Menjalankan streamlink untuk memantau/merekam live...")
            self.status = "Merekam Live..."
            
            # Jalankan subprocess
            self.active_process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1
            )

            # Baca output streamlink secara real-time ke logger
            for line in self.active_process.stdout:
                logger.info(f"[Streamlink] {line.rstrip()}")
            
            self.active_process.wait()
            exit_code = self.active_process.returncode
            logger.info(f"Streamlink selesai dengan exit code: {exit_code}")
            self.active_process = None

            # Cek hasil rekaman
            if os.path.exists(video_file) and os.path.getsize(video_file) > 0:
                logger.info(f"Rekaman selesai (Streamer Offline / Putus). Memulai unggah ke Internet Archive...")
                self.status = "Mengunggah Live..."
                upload_ok = upload_to_ia([video_file], "live", self.active_url)
                if upload_ok:
                    self.status = "Sukses"
                    logger.info("Perekaman dan pengunggahan Live berhasil diselesaikan.")
                else:
                    self.status = "Error"
                    logger.error("Gagal mengunggah rekaman Live ke Internet Archive.")
            else:
                # Bersihkan file kosong jika terbuat
                if os.path.exists(video_file):
                    try:
                        os.remove(video_file)
                    except Exception as e:
                        logger.error(f"Gagal menghapus berkas kosong {video_file}: {e}")
                logger.info("Tidak ada data live yang direkam (streamer offline).")

            if self.stop_event.is_set():
                break

            logger.info(f"Siklus selesai. Menunggu {self.check_interval} detik sebelum pengecekan berikutnya...")
            # Istirahat dengan pengecekan stop_event berkala
            for _ in range(self.check_interval):
                if self.stop_event.is_set():
                    break
                time.sleep(1)

        # Keluar dari loop karena distop
        logger.info("Loop Live Stream berakhir.")

    def _recording_vod_one_shot(self):
        logger.info(f"Memulai perekaman VOD: {self.active_url}")
        timestamp = time.strftime("%Y%m%d_%H%M%S")
        channel_name = self.active_url.strip("/").split("/")[-1].split("?")[0]
        vod_file = os.path.join(self.save_folder, f"{channel_name}_vod_{timestamp}.ts")

        cmd = [
            sys.executable, "-m", "streamlink",
            self.active_url,
            self.active_quality,
            "-o", vod_file,
            "--retry-streams", "30"
        ]

        # Jalankan subprocess
        self.active_process = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1
        )

        # Baca output streamlink secara real-time ke logger
        for line in self.active_process.stdout:
            logger.info(f"[Streamlink VOD] {line.rstrip()}")

        self.active_process.wait()
        exit_code = self.active_process.returncode
        logger.info(f"Streamlink VOD selesai dengan exit code: {exit_code}")
        self.active_process = None

        if self.stop_event.is_set():
            logger.info("Perekaman VOD dihentikan oleh user.")
            if os.path.exists(vod_file):
                try:
                    os.remove(vod_file)
                except:
                    pass
            self.status = "Idle"
            clear_state()
            return

        # Cek hasil rekaman
        if exit_code == 0 and os.path.exists(vod_file) and os.path.getsize(vod_file) > 0:
            logger.info("Pengunduhan VOD selesai. Memulai unggah ke Internet Archive...")
            self.status = "Mengunggah VOD..."
            upload_ok = upload_to_ia([vod_file], "vod", self.active_url)
            if upload_ok:
                self.status = "Sukses"
                logger.info("Perekaman VOD dan pengunggahan berhasil.")
                clear_state()
            else:
                self.status = "Error"
                logger.error("Gagal mengunggah berkas VOD ke Internet Archive.")
                save_state(self.active_mode, self.active_url, self.active_quality, "error")
        else:
            logger.error("Perekaman VOD gagal atau file kosong.")
            if os.path.exists(vod_file):
                try:
                    os.remove(vod_file)
                except:
                    pass
            self.status = "Error"
            save_state(self.active_mode, self.active_url, self.active_quality, "error")
