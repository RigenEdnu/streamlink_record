# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview
Automated Kick.com live stream & VOD archiver designed to run on Hugging Face Spaces (Docker SDK) with a Gradio web interface. It monitors channels or VODs, records them via Streamlink/FFmpeg, uploads completed recordings to Internet Archive, and cleans up local storage.

## Key Commands

### Local Development & Execution
```bash
# Install dependencies
pip install -r requirements.txt

# Run the Gradio application
python app.py
```

### Docker
```bash
# Build image (matches Hugging Face Spaces environment)
docker build -t live-streamlink-v2 .

# Run container with required environment variables
docker run -p 7860:7860 \
  -e IA_ACCESS_KEY="your_access_key" \
  -e IA_SECRET_KEY="your_secret_key" \
  -e DEFAULT_LIVE_CHANNEL="https://kick.com/channel_name" \
  live-streamlink-v2
```

## Architecture & Core Modules

- `app.py`: Entry point and Gradio Web UI. Hosts UI tabs for Live/VOD controls, live logs viewer, system status/statistics dashboard, and the Library Checker tool.
- `modules/recorder_manager.py`: Singleton `RecorderManager` orchestrating stream monitoring, subprocess spawning (`streamlink` CLI with FFmpeg), recording lifecycle, statistics tracking, and triggering post-recording uploads.
- `modules/uploader.py`: `upload_to_ia()` handles uploading finished recording files to Internet Archive using the `internetarchive` Python SDK, metadata generation, and local file cleanup post-upload.
- `modules/state_manager.py`: Manages session persistence across restarts (`state.json` or `/data/state.json` for Hugging Face persistent storage).
- `modules/library_checker.py`: Checks installed vs. PyPI package versions (`streamlink`, `internetarchive`, `gradio`) and provides in-app upgrade triggers.
- `modules/utils.py`: Safe file and directory removal/creation helpers.

## Environment Variables

- `IA_ACCESS_KEY` / `IA_SECRET_KEY`: Internet Archive S3 API credentials.
- `APP_PIN`: PIN/Password untuk mengunci akses web UI (opsional, jika dikosongkan tidak ada login lock).
- `APP_USER`: Username untuk login PIN (default: `admin`).
- `DEFAULT_LIVE_CHANNEL`: Initial Kick stream URL populated in the UI (default: `https://kick.com/rezaauditore`).
- `CHECK_INTERVAL`: Stream polling interval in seconds (default: `60`).
- `SAVE_FOLDER`: Local output folder for active recordings (default: `hasil_rekaman`).
- `AGE_PUBLIC_KEY`: Public key `age1...` untuk mengenkripsi hasil video sebelum diunggah ke Internet Archive (opsional jika `REQUIRE_ENCRYPTION=false`).
- `REQUIRE_ENCRYPTION`: Wajibkan enkripsi sebelum upload (default: `true`; jika `true` dan `AGE_PUBLIC_KEY` kosong/tidak valid, upload dibatalkan).
