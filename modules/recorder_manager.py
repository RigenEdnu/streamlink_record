import os
import sys
import time
import shutil
import subprocess
import threading
import logging
import re
import signal
from urllib.parse import urlparse
from modules.state_manager import save_state, clear_state, save_queue, load_queue
from modules.uploader import upload_to_ia
from modules.utils import safe_remove_file, resolve_kick_vod_m3u8, resolve_kick_live_m3u8, remux_ts_to_mp4, extract_kick_channel_name, encrypt_file_with_age, is_encryption_required
from typing import Optional

logger = logging.getLogger("Archiver.Recorder")


def validate_stream_url(url: str) -> tuple[bool, str]:
    """
    Memvalidasi URL stream (Kick.com, YouTube, atau direct .m3u8).

    :param url: URL yang akan divalidasi.
    :return: Tuple (is_valid, error_message). Jika valid, error_message kosong.
    """
    if not url or not url.strip():
        return False, "URL tidak boleh kosong."

    url = url.strip()

    # Parse URL
    try:
        parsed = urlparse(url)
    except Exception as e:
        return False, f"Format URL tidak valid: {e}"

    # Cek skema
    if parsed.scheme not in ("http", "https"):
        return False, "URL harus menggunakan protokol http atau https."

    # Direct m3u8
    if ".m3u8" in url.lower():
        return True, ""

    hostname = (parsed.hostname or "").lower()
    is_kick = hostname == "kick.com" or hostname.endswith(".kick.com")
    is_youtube = hostname in ("youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be")

    if not (is_kick or is_youtube):
        return False, "Hanya URL dari kick.com, youtube.com, atau direct .m3u8 yang didukung."

    # Cek path tidak kosong
    if not parsed.path or parsed.path == "/":
        return False, "URL harus menyertakan nama channel, video, atau live ID."

    return True, ""


# Backward compatibility alias
validate_kick_url = validate_stream_url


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

        self._status = "Idle"
        self._status_lock = threading.Lock()
        self.active_mode = None
        self.active_url = None
        self.active_quality = None
        self.active_format = "mp4"

        self.active_process = None
        self.active_thread = None
        self.stop_event = threading.Event()

        # Batch Queue System
        self.queue_lock = threading.Lock()
        self.download_queue = []
        self.active_upload_threads = []

        # Restore saved queue state jika ada
        saved_items = load_queue()
        for item in saved_items:
            # Item yang belum tuntas dikembalikan ke status 'Menunggu'
            if item.get("status") in ("Menunggu", "Sedang Mengunduh", "Menunggu Retry"):
                item["status"] = "Menunggu"
                self.download_queue.append(item)

        # Statistics tracking
        self._stats_lock = threading.Lock()
        self._start_time = None
        self._current_file = None
        self._sessions_today = 0
        self._total_bytes_uploaded = 0
        self._last_session_date = None

        # Setup direktori
        if not os.path.exists(self.save_folder):
            os.makedirs(self.save_folder)

        self._initialized = True

    def get_status(self) -> str:
        with self._status_lock:
            return self._status

    def _set_status(self, new_status: str):
        with self._status_lock:
            self._status = new_status

    def is_active(self) -> bool:
        return self.active_thread is not None and self.active_thread.is_alive()

    def get_statistics(self) -> dict:
        """
        Mengambil statistik perekaman saat ini.

        :return: Dictionary berisi statistik perekaman.
        """
        with self._stats_lock:
            stats = {
                "is_recording": self.is_active(),
                "mode": self.active_mode or "-",
                "url": self.active_url or "-",
                "quality": self.active_quality or "-",
                "start_time": self._start_time,
                "duration_seconds": 0,
                "current_file": self._current_file,
                "file_size_bytes": 0,
                "file_size_mb": 0.0,
                "sessions_today": self._sessions_today,
                "total_uploaded_mb": round(self._total_bytes_uploaded / (1024 * 1024), 2)
            }

            # Hitung durasi jika sedang merekam
            if self._start_time and self.is_active():
                stats["duration_seconds"] = int(time.time() - self._start_time)

            # Cek ukuran file saat ini
            if self._current_file and os.path.exists(self._current_file):
                try:
                    file_size = os.path.getsize(self._current_file)
                    stats["file_size_bytes"] = file_size
                    stats["file_size_mb"] = round(file_size / (1024 * 1024), 2)

                    # Hitung bitrate dan download speed jika ada durasi
                    if stats["duration_seconds"] > 0:
                        bitrate_kbps = (file_size * 8) / (stats["duration_seconds"] * 1000)
                        stats["bitrate_kbps"] = round(bitrate_kbps, 0)
                        speed_mbps = (file_size / (1024 * 1024)) / stats["duration_seconds"]
                        stats["speed_mbps"] = round(speed_mbps, 2)
                except OSError:
                    pass

            # Cek sisa storage disk container
            try:
                total_b, used_b, free_b = shutil.disk_usage(".")
                stats["disk_total_gb"] = round(total_b / (1024 ** 3), 1)
                stats["disk_used_gb"] = round(used_b / (1024 ** 3), 1)
                stats["disk_free_gb"] = round(free_b / (1024 ** 3), 1)
                stats["disk_used_pct"] = round((used_b / total_b) * 100, 1)
            except Exception:
                stats["disk_total_gb"] = 50.0
                stats["disk_used_gb"] = 0.0
                stats["disk_free_gb"] = 50.0
                stats["disk_used_pct"] = 0.0

            return stats

    def _update_stats_start(self, file_path: str):
        """Update statistik saat mulai merekam."""
        with self._stats_lock:
            self._start_time = time.time()
            self._current_file = file_path

            # Reset counter harian jika tanggal berubah
            today = time.strftime("%Y-%m-%d")
            if self._last_session_date != today:
                self._sessions_today = 0
                self._last_session_date = today

    def _update_stats_success(self, file_size: int):
        """Update statistik saat rekaman sukses."""
        with self._stats_lock:
            self._sessions_today += 1
            self._total_bytes_uploaded += file_size
            self._start_time = None
            self._current_file = None

    def _prepare_file_for_upload(self, file_path: str, update_status: bool = True) -> Optional[str]:
        """
        Persiapkan file untuk upload: enkripsi jika diperlukan.

        :param file_path: Path file yang akan diupload.
        :param update_status: Apakah update status UI ke 'Mengenkripsi Video...'.
        :return: Path file terenkripsi (.age) atau file asli jika tidak dienkripsi, None jika gagal.
        """
        public_key = os.getenv("AGE_PUBLIC_KEY", "").strip()
        require_enc = is_encryption_required()

        if not public_key:
            if require_enc:
                logger.error("Enkripsi wajib aktif (REQUIRE_ENCRYPTION=true), tetapi AGE_PUBLIC_KEY kosong. Upload dibatalkan.")
                return None
            if not require_enc:
                return file_path

        if public_key:
            if update_status:
                self._set_status("Mengenkripsi Video...")
            encrypted_path = encrypt_file_with_age(file_path, public_key)
            if not encrypted_path or not os.path.exists(encrypted_path):
                logger.error("Enkripsi video gagal. Upload dibatalkan demi keamanan.")
                return None
            return encrypted_path

        return file_path

    def start(self, mode: str, url: str, quality: str, output_format: str = "mp4") -> bool:
        """
        Memulai proses perekaman di latar belakang (Live atau VOD).
        """
        with self._lock:
            if self.is_active():
                logger.warning("Proses perekaman sudah berjalan.")
                return False

            # Validasi URL
            is_valid, error_msg = validate_kick_url(url)
            if not is_valid:
                logger.error(f"URL tidak valid: {error_msg}")
                self._set_status("Error")
                return False

            self.active_mode = mode
            self.active_url = url.strip()
            self.active_quality = quality.strip()
            self.active_format = output_format.strip().lower()
            self.stop_event.clear()

            # Update status awal
            if mode == "live":
                self._set_status("Merekam Live...")
            else:
                self._set_status("Merekam VOD...")

            # Simpan state ke berkas untuk persistence
            save_state(self.active_mode, self.active_url, self.active_quality, "recording", self.active_format)

            # Jalankan background thread
            self.active_thread = threading.Thread(
                target=self._run_recording_loop,
                daemon=True
            )
            self.active_thread.start()
            logger.info(f"Background thread dimulai untuk mode={mode}, url={url}, quality={quality}, format={self.active_format}")
            return True

    def stop(self) -> bool:
        """
        Menghentikan proses perekaman secara paksa.
        """
        with self._lock:
            if not self.is_active():
                logger.warning("Tidak ada proses aktif yang berjalan untuk dihentikan.")
                self._set_status("Idle")
                clear_state()
                return False

            logger.info("Menghentikan proses perekaman atas permintaan pengguna...")
            self.stop_event.set()

            # Hentikan subprocess streamlink beserta seluruh process group (termasuk FFmpeg child)
            if self.active_process:
                try:
                    logger.info("Mengirim sinyal terminasi ke process group streamlink...")
                    if hasattr(os, "killpg") and hasattr(os, "getpgid"):
                        os.killpg(os.getpgid(self.active_process.pid), signal.SIGTERM)
                    else:
                        self.active_process.terminate()
                    self.active_process.wait(timeout=5)
                    logger.info("Subprocess streamlink berhasil dihentikan.")
                except subprocess.TimeoutExpired:
                    logger.warning("Subprocess tidak merespons terminasi. Mematikan paksa...")
                    if hasattr(os, "killpg") and hasattr(os, "getpgid"):
                        try:
                            os.killpg(os.getpgid(self.active_process.pid), signal.SIGKILL)
                        except OSError:
                            pass
                    self.active_process.kill()
                except OSError as e:
                    logger.error(f"Error saat menghentikan subprocess: {e}")
                finally:
                    self.active_process = None

            # Tunggu thread selesai
            if self.active_thread:
                self.active_thread.join(timeout=5)
                self.active_thread = None

            self._set_status("Idle")
            clear_state()
            logger.info("Proses perekaman berhasil dihentikan sepenuhnya.")
            return True

    def add_batch_to_queue(self, video_items: list, quality: str = "best", output_format: str = "mp4") -> int:
        """
        Menambahkan daftar video batch ke antrean download.
        Setiap item: {"url": str, "title": str}
        """
        added = 0
        with self.queue_lock:
            for item in video_items:
                self.download_queue.append({
                    "url": item["url"],
                    "title": item.get("title", "Kick VOD"),
                    "quality": quality,
                    "format": output_format,
                    "status": "Menunggu",
                    "retry_count": 0
                })
                added += 1
            save_queue(self.download_queue)

        logger.info(f"[Batch Queue] {added} video ditambahkan ke antrean.")
        # Jika belum ada rekaman aktif, mulai jalankan antrean
        if not self.is_active():
            threading.Thread(target=self._process_batch_queue, daemon=True).start()

        return added

    def get_queue_status(self) -> list:
        with self.queue_lock:
            return list(self.download_queue)

    def _process_batch_queue(self):
        """
        Eksekusi antrean VOD dengan Pipeline Paralel (Opsi A) & Persistent Retry:
        Download video berikutnya berlangsung di background bersamaan dengan upload video sebelumnya.
        """
        while True:
            # Disk space guard: Cek sisa disk sebelum mengambil item antrean berikutnya
            try:
                _, _, free_bytes = shutil.disk_usage(self.save_folder)
                free_gb = free_bytes / (1024 ** 3)
                if free_gb < 5.0:
                    logger.warning(f"[Disk Guard] Sisa disk rendah ({free_gb:.2f} GB < 5 GB). Menunggu upload selesai...")
                    self._set_status("Menunggu Ruang Disk...")
                    while free_gb < 5.0 and not self.stop_event.is_set():
                        time.sleep(10)
                        _, _, free_bytes = shutil.disk_usage(self.save_folder)
                        free_gb = free_bytes / (1024 ** 3)
            except Exception as e:
                logger.debug(f"[Disk Guard] Gagal membaca sisa disk: {e}")

            current_item = None
            with self.queue_lock:
                # Cari item antrean pertama yang statusnya 'Menunggu'
                for item in self.download_queue:
                    if item["status"] == "Menunggu":
                        current_item = item
                        item["status"] = "Sedang Mengunduh"
                        save_queue(self.download_queue)
                        break

            if not current_item or self.stop_event.is_set():
                break

            logger.info(f"[Batch Queue] Memproses antrean: {current_item['title']} ({current_item['url']})")
            # Eksekusi download 1 VOD
            success = self._download_single_vod_item(current_item)
            with self.queue_lock:
                if not success:
                    # Cek retry jika download gagal
                    current_item["retry_count"] = current_item.get("retry_count", 0) + 1
                    if current_item["retry_count"] <= 3:
                        current_item["status"] = "Menunggu Retry"
                        logger.warning(f"[Batch Queue] Download gagal ({current_item['title']}). Schedule retry {current_item['retry_count']}/3...")
                    else:
                        current_item["status"] = "Gagal"
                save_queue(self.download_queue)

        with self.queue_lock:
            # Reset retry items yang terjadwal agar dicoba lagi
            has_retries = False
            for item in self.download_queue:
                if item["status"] == "Menunggu Retry":
                    item["status"] = "Menunggu"
                    has_retries = True
            save_queue(self.download_queue)

        if has_retries and not self.stop_event.is_set():
            time.sleep(15)  # Backoff delay sebelum memproses retry
            return self._process_batch_queue()

        with self.queue_lock:
            # Bersihkan item jika semua antrean selesai
            if not any(i["status"] in ("Menunggu", "Sedang Mengunduh", "Menunggu Retry") for i in self.download_queue):
                self.download_queue.clear()
                save_queue(self.download_queue)
        self._set_status("Idle")

    def _download_single_vod_item(self, item: dict) -> bool:
        """Helper untuk mendownload dan memicu upload paralel di background thread."""
        target_url = item["url"]
        quality = item.get("quality", "best")
        output_format = item.get("format", "mp4")
        timestamp = time.strftime("%Y%m%d_%H%M%S")

        stream_target_url = target_url
        if ".m3u8" not in stream_target_url.lower():
            resolved, _ = resolve_kick_vod_m3u8(target_url)
            if resolved:
                stream_target_url = resolved

        channel_name = extract_kick_channel_name(target_url, default="unknown")
        vod_file = os.path.join(self.save_folder, f"kick_{channel_name}_vod_{timestamp}.ts")
        self._update_stats_start(vod_file)
        self._set_status(f"Mengunduh: {item['title'][:25]}...")

        quality_arg = quality if quality in ("best", "worst") else f"{quality},best"
        cmd = [
            sys.executable, "-m", "streamlink",
            stream_target_url,
            quality_arg,
            "-o", vod_file,
            "--retry-streams", "30",
            "--retry-open", "3",
            "--stream-segment-threads", "2"
        ]

        try:
            self.active_process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                start_new_session=True
            )
            for line in self.active_process.stdout:
                pass
            self.active_process.wait()
            exit_code = self.active_process.returncode
        except Exception as e:
            logger.error(f"Error streamlink batch: {e}")
            return False
        finally:
            self.active_process = None

        if exit_code == 0 and os.path.exists(vod_file) and os.path.getsize(vod_file) > 0:
            final_file = vod_file
            if output_format == "mp4":
                self._set_status(f"Remuxing MP4: {item['title'][:20]}...")
                mp4_out = remux_ts_to_mp4(vod_file)
                if mp4_out and os.path.exists(mp4_out):
                    final_file = mp4_out

            final_file = self._prepare_file_for_upload(final_file, update_status=False)
            if not final_file:
                return False

            file_size = os.path.getsize(final_file)
            self._update_stats_success(file_size)

            # Opsi A: Luncurkan proses upload di BACKGROUND THREAD dengan retry logic & backoff
            def async_upload_with_retry(f_path, u_target, title_name):
                logger.info(f"[Parallel Pipeline] Memulai background upload untuk {f_path} ({title_name})...")
                max_upload_retries = 3
                success = False
                for attempt in range(1, max_upload_retries + 1):
                    try:
                        success = upload_to_ia([f_path], "vod", u_target)
                        if success:
                            logger.info(f"[Parallel Pipeline] Upload sukses ({title_name}) pada percobaan ke-{attempt}")
                            break
                    except Exception as upload_err:
                        logger.error(f"[Parallel Pipeline] Upload exception ({title_name}) percobaan {attempt}: {upload_err}")

                    if attempt < max_upload_retries:
                        backoff_sec = attempt * 20
                        logger.warning(f"[Parallel Pipeline] Upload gagal. Retry {attempt}/{max_upload_retries} dalam {backoff_sec} detik...")
                        time.sleep(backoff_sec)

                if not success:
                    logger.error(f"[Parallel Pipeline] Upload permanen gagal setelah {max_upload_retries}x percobaan: {f_path}")

            # Prune thread yang sudah mati dari tracker
            self.active_upload_threads = [t for t in self.active_upload_threads if t.is_alive()]

            t_upload = threading.Thread(target=async_upload_with_retry, args=(final_file, target_url, item.get('title', 'Kick VOD')), daemon=True)
            t_upload.start()
            self.active_upload_threads.append(t_upload)
            return True

        safe_remove_file(vod_file)
        return False

    def _run_recording_loop(self):
        """
        Logika eksekusi utama thread perekaman.
        """
        try:
            if self.active_mode == "live":
                self._recording_live_loop()
            elif self.active_mode == "vod":
                self._recording_vod_one_shot()
        except OSError as e:
            logger.error(f"Kesalahan I/O pada thread perekaman: {e}")
            self._set_status("Error")
            save_state(self.active_mode, self.active_url, self.active_quality, "error")
        except subprocess.SubprocessError as e:
            logger.error(f"Kesalahan subprocess pada thread perekaman: {e}")
            self._set_status("Error")
            save_state(self.active_mode, self.active_url, self.active_quality, "error")

    def _recording_live_loop(self):
        logger.info(f"Memulai loop pemantauan Live Stream untuk channel: {self.active_url}")

        while not self.stop_event.is_set():
            timestamp = time.strftime("%Y%m%d_%H%M%S")
            parsed_u = urlparse(self.active_url)
            hostname = (parsed_u.hostname or "").lower()
            is_youtube = hostname in ("youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be")

            if is_youtube:
                # Parsing identifier channel / user / id dari YouTube URL
                raw_target = parsed_u.path.strip("/").split("/")[-1].split("?")[0] or "youtube"
                channel_name = re.sub(r"[^a-zA-Z0-9_\-]", "", raw_target) or "youtube"
                video_file = os.path.join(self.save_folder, f"youtube_{channel_name}_live_{timestamp}.ts")
            else:
                channel_name = extract_kick_channel_name(self.active_url or "", default="kick")
                video_file = os.path.join(self.save_folder, f"kick_{channel_name}_live_{timestamp}.ts")

            # Update statistik saat mulai
            self._update_stats_start(video_file)

            # Resolve direct m3u8 via API HANYA jika Kick dan bukan direct m3u8
            stream_target_url = self.active_url
            if stream_target_url and not is_youtube and ".m3u8" not in stream_target_url.lower():
                logger.info(f"Mencoba resolve direct stream .m3u8 untuk Kick Live: {self.active_url}")
                resolved_m3u8 = resolve_kick_live_m3u8(self.active_url)
                if resolved_m3u8:
                    stream_target_url = resolved_m3u8
                    logger.info(f"Direct live stream URL berhasil didapat: {stream_target_url}")
                else:
                    logger.warning("Channel offline atau gagal resolve m3u8, fallback ke URL channel langsung.")

            # Setting quality selector: jika bukan 'best', sertakan fallback 'best'
            target_quality = self.active_quality
            if target_quality not in ("best", "worst"):
                target_quality = f"{target_quality},best"

            cmd = [
                sys.executable, "-m", "streamlink",
                stream_target_url,
                target_quality,
                "-o", video_file,
                "--retry-streams", "30",
                "--retry-open", "3",
                "--stream-segment-threads", "2"
            ]

            # Khusus YouTube: tambahkan default stream options agar tidak hang di consent / header
            if is_youtube:
                cmd.extend([
                    "--http-header", "User-Agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                    "--http-header", "Accept-Language=en-US,en;q=0.9"
                ])
            else:
                # Kick m3u8 DVR
                cmd.append("--hls-live-restart")

            logger.info(f"Menjalankan streamlink untuk memantau/merekam live...")
            self._set_status("Merekam Live...")

            try:
                self.active_process = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                    start_new_session=True
                )

                # Baca output streamlink secara real-time ke logger
                for line in self.active_process.stdout:
                    logger.info(f"[Streamlink] {line.rstrip()}")

                self.active_process.wait()
                exit_code = self.active_process.returncode
                logger.info(f"Streamlink selesai dengan exit code: {exit_code}")
            except OSError as e:
                logger.error(f"Gagal menjalankan streamlink: {e}")
                self._set_status("Error")
                break
            finally:
                self.active_process = None

            # Cek hasil rekaman
            if os.path.exists(video_file) and os.path.getsize(video_file) > 0:
                # Jika user memilih format MP4, remux secara instan (-c copy)
                final_upload_file = video_file
                if getattr(self, "active_format", "mp4") == "mp4":
                    self._set_status("Remuxing MP4...")
                    mp4_out = remux_ts_to_mp4(video_file)
                    if mp4_out and os.path.exists(mp4_out):
                        final_upload_file = mp4_out

                final_upload_file = self._prepare_file_for_upload(final_upload_file, update_status=True)
                if not final_upload_file:
                    self._set_status("Error")
                    if self.stop_event.is_set():
                        break
                    continue

                file_size = os.path.getsize(final_upload_file)
                logger.info(f"Rekaman selesai (Streamer Offline / Putus). Memulai unggah ke Internet Archive...")
                self._set_status("Mengunggah Live...")
                upload_ok = upload_to_ia([final_upload_file], "live", self.active_url)
                if upload_ok:
                    self._set_status("Sukses")
                    self._update_stats_success(file_size)
                    logger.info("Perekaman dan pengunggahan Live berhasil diselesaikan.")
                else:
                    self._set_status("Error")
                    logger.error("Gagal mengunggah rekaman Live ke Internet Archive.")
            else:
                # Bersihkan file kosong jika terbuat
                safe_remove_file(video_file)
                logger.info("Tidak ada data live yang direkam (streamer offline).")

            if self.stop_event.is_set():
                break

            logger.info(f"Siklus selesai. Menunggu {self.check_interval} detik sebelum pengecekan berikutnya...")
            for _ in range(self.check_interval):
                if self.stop_event.is_set():
                    break
                time.sleep(1)

        logger.info("Loop Live Stream berakhir.")

    def _recording_vod_one_shot(self):
        logger.info(f"Memulai perekaman VOD: {self.active_url}")
        timestamp = time.strftime("%Y%m%d_%H%M%S")

        # Resolving URL VOD Kick jika input berupa link halaman kick.com
        stream_target_url = self.active_url
        if ".m3u8" not in stream_target_url.lower():
            logger.info("Mencoba resolve direct master.m3u8 dari VOD Kick...")
            resolved_m3u8, title = resolve_kick_vod_m3u8(self.active_url)
            if resolved_m3u8:
                stream_target_url = resolved_m3u8
                logger.info(f"Direct stream URL berhasil didapat: {stream_target_url}")
            else:
                logger.warning("Gagal resolve direct m3u8 via API, mencoba fallback ke streamlink langsung.")

        # Parsing nama channel dari URL VOD
        channel_name = extract_kick_channel_name(self.active_url or "", default="unknown")
        vod_file = os.path.join(self.save_folder, f"kick_{channel_name}_vod_{timestamp}.ts")

        # Update statistik saat mulai
        self._update_stats_start(vod_file)

        # Mapping quality fallback
        quality_arg = self.active_quality
        if quality_arg in ("best", "worst"):
            pass
        elif "p" in quality_arg:
            quality_arg = f"{quality_arg},best"

        cmd = [
            sys.executable, "-m", "streamlink",
            stream_target_url,
            quality_arg,
            "-o", vod_file,
            "--retry-streams", "30",
            "--retry-open", "3",
            "--stream-segment-threads", "2"
        ]

        try:
            self.active_process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                start_new_session=True
            )

            # Baca output streamlink secara real-time ke logger
            for line in self.active_process.stdout:
                logger.info(f"[Streamlink VOD] {line.rstrip()}")

            self.active_process.wait()
            exit_code = self.active_process.returncode
            logger.info(f"Streamlink VOD selesai dengan exit code: {exit_code}")
        except OSError as e:
            logger.error(f"Gagal menjalankan streamlink untuk VOD: {e}")
            self._set_status("Error")
            save_state(self.active_mode, self.active_url, self.active_quality, "error")
            return
        finally:
            self.active_process = None

        if self.stop_event.is_set():
            logger.info("Perekaman VOD dihentikan oleh user.")
            safe_remove_file(vod_file)
            self._set_status("Idle")
            clear_state()
            return

        # Cek hasil rekaman
        if exit_code == 0 and os.path.exists(vod_file) and os.path.getsize(vod_file) > 0:
            # Jika user memilih format MP4, remux secara instan (-c copy)
            final_upload_file = vod_file
            if getattr(self, "active_format", "mp4") == "mp4":
                self._set_status("Remuxing MP4...")
                mp4_out = remux_ts_to_mp4(vod_file)
                if mp4_out and os.path.exists(mp4_out):
                    final_upload_file = mp4_out

            final_upload_file = self._prepare_file_for_upload(final_upload_file, update_status=True)
            if not final_upload_file:
                self._set_status("Error")
                save_state(self.active_mode, self.active_url, self.active_quality, "error", self.active_format)
                return

            file_size = os.path.getsize(final_upload_file)
            logger.info("Pengunduhan VOD selesai. Memulai unggah ke Internet Archive...")
            self._set_status("Mengunggah VOD...")
            upload_ok = upload_to_ia([final_upload_file], "vod", self.active_url)
            if upload_ok:
                self._set_status("Sukses")
                self._update_stats_success(file_size)
                logger.info("Perekaman VOD dan pengunggahan berhasil.")
                clear_state()
            else:
                self._set_status("Error")
                logger.error("Gagal mengunggah berkas VOD ke Internet Archive.")
                save_state(self.active_mode, self.active_url, self.active_quality, "error", self.active_format)
        else:
            logger.error("Perekaman VOD gagal atau file kosong.")
            safe_remove_file(vod_file)
            self._set_status("Error")
            save_state(self.active_mode, self.active_url, self.active_quality, "error")
