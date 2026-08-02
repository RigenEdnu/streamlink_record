"""
Modul untuk mengecek versi terbaru dari semua library yang digunakan.
Terintegrasi dengan Gradio UI untuk Hugging Face Spaces.
"""

import subprocess
import sys
import json
import urllib.request
import urllib.error
from typing import Dict, Tuple, Optional, List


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


def check_all_packages() -> str:
    """
    Mengecek semua package dan mengembalikan hasil dalam format HTML.
    Untuk ditampilkan langsung di Gradio UI.
    """
    # Daftar library dari requirements.txt + dependencies penting
    packages = [
        "streamlink",
        "internetarchive",
        "gradio",
        "requests",
        "urllib3",
        "certifi",
        "pysocks",
        "websocket-client",
    ]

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

    # Info tambahan jika ada update
    if updates_available:
        html += f"""
        <div style="background: #fff3cd; padding: 12px; border-radius: 8px; margin-top: 15px; border-left: 4px solid #f39c12;">
            <strong>💡 Info:</strong> {len(updates_available)} package memiliki versi terbaru.
            Untuk update, rebuild Docker image atau jalankan: <code style="background: #f5f5f5; padding: 2px 6px; border-radius: 4px;">pip install --upgrade {' '.join(updates_available)}</code>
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


if __name__ == "__main__":
    # Untuk testing standalone
    print(check_all_packages())
