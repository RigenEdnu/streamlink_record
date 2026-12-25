"""
Modul untuk mengecek versi terbaru dari semua library yang digunakan.
Terintegrasi dengan Gradio UI untuk Hugging Face Spaces.
Dengan fitur auto-update untuk library yang sudah terinstall.
"""

import os
import subprocess
import sys
import json
import urllib.request
import urllib.error
import threading
import logging
from typing import Dict, Tuple, Optional, List

logger = logging.getLogger("Archiver.LibraryChecker")


def get_installed_version(package_name: str) -> Optional[str]:
    """Mendapatkan versi package yang terinstall."""
    try:
        result = subprocess.run(
            [sys.executable, "-m", "pip", "show", package_name],
            capture_output=True,
            text=True,
            timeout=30
        )
        if result.returncode == 0:
            for line in result.stdout.split("\n"):
                if line.startswith("Version:"):
                    return line.split(":", 1)[1].strip()
        return None
    except Exception:
        return None


def get_latest_version_pypi(package_name: str) -> Optional[str]:
    """Mendapatkan versi terbaru dari PyPI."""
    try:
        url = f"https://pypi.org/pypi/{package_name}/json"
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as response:
            data = json.loads(response.read().decode())
            return data["info"]["version"]
    except Exception:
        return None


def update_packages(packages: List[str]) -> Tuple[bool, str]:
    """
    Mengupdate package yang sudah terinstall.
    Returns: (success, output_message)
    """
    if not packages:
        return False, "Tidak ada package untuk diupdate."

    try:
        logger.info(f"Mulai mengupdate package: {', '.join(packages)}")
        result = subprocess.run(
            [sys.executable, "-m", "pip", "install", "--upgrade"] + packages,
            capture_output=True,
            text=True,
            timeout=300  # 5 menit timeout
        )

        if result.returncode == 0:
            logger.info(f"Berhasil mengupdate package: {', '.join(packages)}")
            return True, result.stdout
        else:
            logger.error(f"Gagal mengupdate package: {result.stderr}")
            return False, result.stderr
    except subprocess.TimeoutExpired:
        logger.error("Timeout saat mengupdate package")
        return False, "Timeout: Proses update memakan waktu terlalu lama."
    except Exception as e:
        logger.error(f"Error saat mengupdate package: {e}")
        return False, str(e)


def get_project_packages() -> List[str]:
    """
    Membaca semua package langsung dari berkas requirements.txt project secara dinamis,
    ditambah dengan core dependencies yang relevan.
    """
    packages = []
    req_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "requirements.txt")
    if not os.path.exists(req_path):
        req_path = "requirements.txt"

    if os.path.exists(req_path):
        try:
            with open(req_path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#"):
                        # Ambil nama package (hilangkan version specifiers like ==, >=, dll)
                        pkg_name = line.split("==")[0].split(">=")[0].split("<=")[0].split("~=")[0].split("[")[0].strip()
                        if pkg_name and pkg_name not in packages:
                            packages.append(pkg_name)
        except Exception as e:
            logger.error(f"Gagal membaca requirements.txt: {e}")

    # Tambahkan dependensi inti umum jika belum ada
    extra_deps = ["requests", "urllib3", "certifi"]
    for dep in extra_deps:
        if dep not in packages:
            packages.append(dep)

    return packages


def check_all_packages(auto_update: bool = False) -> str:
    """
    Mengecek semua package dan mengembalikan hasil dalam format HTML.
    Jika auto_update=True, akan otomatis update package yang sudah terinstall.

    Untuk ditampilkan langsung di Gradio UI.
    """
    # Ambil daftar package secara dinamis dari requirements.txt
    packages = get_project_packages()

    results: List[Dict] = []
    updates_available = []
    not_installed = []
    errors = []

    for package in packages:
        installed = get_installed_version(package)
        latest = get_latest_version_pypi(package)

        if installed is None:
            status = "not_installed"
            not_installed.append(package)
        elif latest is None:
            status = "error"
            errors.append(package)
        elif installed == latest:
            status = "up_to_date"
        else:
            status = "update_available"
            updates_available.append(package)

        results.append({
            "package": package,
            "installed": installed or "-",
            "latest": latest or "-",
            "status": status
        })

    # Auto-update jika diaktifkan dan ada update tersedia
    update_result = None
    if auto_update and updates_available:
        logger.info(f"Auto-update diaktifkan. Mengupdate {len(updates_available)} package...")
        success, output = update_packages(updates_available)
        update_result = {
            "success": success,
            "packages": updates_available,
            "output": output
        }

        # Refresh hasil setelah update
        if success:
            for i, r in enumerate(results):
                if r["package"] in updates_available:
                    new_installed = get_installed_version(r["package"])
                    if new_installed:
                        r["installed"] = new_installed
                        if new_installed == r["latest"]:
                            r["status"] = "up_to_date"

    # Generate HTML output
    html = """
    <div style="font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;">
        <h3 style="margin-bottom: 15px; color: #2c3e50;">📦 Library Version Checker</h3>

        <table style="width: 100%; border-collapse: collapse; margin-bottom: 20px;">
            <thead>
                <tr style="background: #34495e; color: white;">
                    <th style="padding: 12px; text-align: left; border-radius: 8px 0 0 0;">Package</th>
                    <th style="padding: 12px; text-align: center;">Installed</th>
                    <th style="padding: 12px; text-align: center;">Latest</th>
                    <th style="padding: 12px; text-align: center; border-radius: 0 8px 0 0;">Status</th>
                </tr>
            </thead>
            <tbody>
    """

    for i, r in enumerate(results):
        # Warna baris bergantian
        bg_color = "#f8f9fa" if i % 2 == 0 else "white"

        # Status badge
        if r["status"] == "up_to_date":
            status_badge = '<span style="background: #27ae60; color: white; padding: 4px 10px; border-radius: 12px; font-size: 11px;">✅ UP TO DATE</span>'
        elif r["status"] == "update_available":
            status_badge = '<span style="background: #f39c12; color: white; padding: 4px 10px; border-radius: 12px; font-size: 11px;">🔄 UPDATE</span>'
        elif r["status"] == "not_installed":
            status_badge = '<span style="background: #e74c3c; color: white; padding: 4px 10px; border-radius: 12px; font-size: 11px;">❌ MISSING</span>'
        else:
            status_badge = '<span style="background: #95a5a6; color: white; padding: 4px 10px; border-radius: 12px; font-size: 11px;">⚠️ ERROR</span>'

        html += f"""
                <tr style="background: {bg_color};">
                    <td style="padding: 10px; border-bottom: 1px solid #e0e0e0;"><strong>{r['package']}</strong></td>
                    <td style="padding: 10px; text-align: center; border-bottom: 1px solid #e0e0e0;">{r['installed']}</td>
                    <td style="padding: 10px; text-align: center; border-bottom: 1px solid #e0e0e0;">{r['latest']}</td>
                    <td style="padding: 10px; text-align: center; border-bottom: 1px solid #e0e0e0;">{status_badge}</td>
                </tr>
        """

    html += """
            </tbody>
        </table>
    """

    # Ringkasan
    html += """
        <div style="background: #ecf0f1; padding: 15px; border-radius: 8px; margin-top: 15px;">
            <h4 style="margin: 0 0 10px 0; color: #2c3e50;">📊 Summary</h4>
            <div style="display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; text-align: center;">
    """

    total = len(packages)
    up_to_date_count = sum(1 for r in results if r["status"] == "up_to_date")

    html += f"""
                <div style="background: white; padding: 10px; border-radius: 6px;">
                    <div style="font-size: 11px; color: #7f8c8d;">Total Checked</div>
                    <div style="font-size: 20px; font-weight: bold; color: #3498db;">{total}</div>
                </div>
                <div style="background: white; padding: 10px; border-radius: 6px;">
                    <div style="font-size: 11px; color: #7f8c8d;">Up To Date</div>
                    <div style="font-size: 20px; font-weight: bold; color: #27ae60;">{up_to_date_count}</div>
                </div>
                <div style="background: white; padding: 10px; border-radius: 6px;">
                    <div style="font-size: 11px; color: #7f8c8d;">Update Available</div>
                    <div style="font-size: 20px; font-weight: bold; color: #f39c12;">{len(updates_available)}</div>
                </div>
                <div style="background: white; padding: 10px; border-radius: 6px;">
                    <div style="font-size: 11px; color: #7f8c8d;">Not Installed</div>
                    <div style="font-size: 20px; font-weight: bold; color: #e74c3c;">{len(not_installed)}</div>
                </div>
            </div>
        </div>
    """

    # Tampilkan hasil auto-update jika ada
    if update_result:
        if update_result["success"]:
            html += f"""
            <div style="background: #d4edda; padding: 12px; border-radius: 8px; margin-top: 15px; border-left: 4px solid #27ae60;">
                <strong>✅ Auto-Update Berhasil!</strong><br>
                <span style="font-size: 12px;">Package yang diupdate: {', '.join(update_result['packages'])}</span>
            </div>
            """
        else:
            html += f"""
            <div style="background: #f8d7da; padding: 12px; border-radius: 8px; margin-top: 15px; border-left: 4px solid #e74c3c;">
                <strong>❌ Auto-Update Gagal!</strong><br>
                <span style="font-size: 12px;">Error: {update_result['output'][:200]}...</span>
            </div>
            """

    # Info tambahan jika ada update tapi tidak auto-update
    elif updates_available:
        html += f"""
        <div style="background: #fff3cd; padding: 12px; border-radius: 8px; margin-top: 15px; border-left: 4px solid #f39c12;">
            <strong>💡 Info:</strong> {len(updates_available)} package memiliki versi terbaru.<br>
            <span style="font-size: 12px;">Klik tombol <strong>"🔄 Update All"</strong> untuk mengupdate secara otomatis.</span>
        </div>
        """

    if not_installed:
        html += f"""
        <div style="background: #f8d7da; padding: 12px; border-radius: 8px; margin-top: 15px; border-left: 4px solid #e74c3c;">
            <strong>⚠️ Peringatan:</strong> Package berikut belum terinstall: {', '.join(not_installed)}
        </div>
        """

    html += "</div>"

    return html


def check_and_update_all() -> str:
    """Wrapper function untuk auto-update."""
    return check_all_packages(auto_update=True)


if __name__ == "__main__":
    # Untuk testing standalone
    print(check_all_packages())


def get_packages_status(requirements_path: Optional[str] = None) -> List[Dict]:
    """Mengembalikan status versi package dalam bentuk list[dict] untuk API JSON."""
    root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if requirements_path is None:
        web_req = os.path.join(root_dir, "requirements-web.txt")
        requirements_path = web_req if os.path.exists(web_req) else os.path.join(root_dir, "requirements.txt")

    packages: List[str] = []
    if os.path.exists(requirements_path):
        with open(requirements_path, "r", encoding="utf-8") as f:
            for line in f:
                raw = line.strip()
                if raw and not raw.startswith("#"):
                    name = raw.split("==")[0].split(">=")[0].split("<=")[0].split("~=")[0].split("[")[0].strip()
                    if name and name not in packages:
                        packages.append(name)

    items: List[Dict] = []
    for pkg in packages:
        installed = get_installed_version(pkg)
        latest = get_latest_version_pypi(pkg)
        update_available = bool(installed and latest and installed != latest)
        items.append({
            "name": pkg,
            "installed": installed,
            "latest": latest,
            "update_available": update_available,
        })
    return items
