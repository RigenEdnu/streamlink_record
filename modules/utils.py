import os
import logging

logger = logging.getLogger("Archiver.Utils")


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
