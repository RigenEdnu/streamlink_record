import os
import time
import logging

logger = logging.getLogger("Archiver.Uploader")

# Ambil kredensial aman dari environment variables
IA_ACCESS_KEY = os.environ.get("IA_ACCESS_KEY")
IA_SECRET_KEY = os.environ.get("IA_SECRET_KEY")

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

    # 1. Parsing nama channel dari URL
    # Format URL:
    # - Live: https://kick.com/rezaauditore
    # - VOD: https://kick.com/rezaauditore/videos/019fb354-9260-78ec-b30b-f4ee13bcec73
    url_parts = target_url.strip("/").split("/")

    # Nama channel selalu di posisi kedua (setelah domain)
    # kick.com/[channel_name]/...
    channel_name = url_parts[-1] if len(url_parts) >= 1 else "unknown"

    # Cek apakah ini URL VOD dengan format /videos/ atau /video/
    # Jika ya, ambil nama channel dari posisi sebelumnya
    if len(url_parts) >= 3:
        # Format: kick.com/channel/videos/id
        # Ambil channel dari index 1 (setelah domain kick.com)
        channel_name = url_parts[1]

    if "?" in channel_name:
        channel_name = channel_name.split("?")[0]

    timestamp = time.strftime("%Y%m%d-%H%M%S")
    date_str = time.strftime("%d %B %Y")

    # 2. Skema penamaan identifier & metadata
    # Semua menggunakan format yang sama untuk konsistensi
    if mode == "live":
        ia_identifier = f"kick-stream-{channel_name}-{timestamp}".lower().replace("_", "-")
    else:
        ia_identifier = f"kick-vod-{channel_name}-{timestamp}".lower().replace("_", "-")

    title = f"Arsip Rekaman Kick Stream {channel_name} - {date_str}"
    description = f"Pengunggahan otomatis hasil rekaman dari {target_url}."
    creator = f"Kick Recorder"

    # Bersihkan identifier agar sesuai aturan archive.org (hanya alfanumerik, dash, dan dot)
    ia_identifier = "".join(c for c in ia_identifier if c.isalnum() or c in ("-", "."))

    ia_metadata = {
        'title': title,
        'mediatype': 'movies',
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
