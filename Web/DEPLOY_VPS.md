# Panduan Deploy VPS & Cloudflare Tunnel (Live_StreamlinkV2 Web)

## 1. Persiapan Repo di VPS
```bash
git clone <url-repo-kamu> Live_StreamlinkV2
cd Live_StreamlinkV2
git checkout feat/web-dashboard-kick
```
*(Ganti branch jika nanti sudah di-merge ke branch utama.)*

## 2. Install Hemat Disk
Jalankan di root repo pada VPS:
```bash
bash scripts/install-vps.sh
```

## 3. Generate Password Hash (Wajib Sebelum Publik)
```bash
.venv/bin/python -m Web.auth
```
Salin baris `APP_PASSWORD_HASH=...` ke `.env` (jangan pernah commit `.env` ke Git).

## 4. Contoh `.env`
```env
HOST=127.0.0.1
PORT=8000
DATA_DIR=./data
SAVE_FOLDER=hasil_rekaman
MIN_FREE_DISK_GB=1.5
DEFAULT_LIVE_CHANNEL=https://kick.com/rezaauditore
APP_USER=admin
APP_PASSWORD_HASH=pbkdf2_sha256$...
IA_ACCESS_KEY=...
IA_SECRET_KEY=...
AGE_PUBLIC_KEY=age1...
REQUIRE_ENCRYPTION=true
```
Amankan file `.env`:
```bash
chmod 600 .env
```

## 5. Uji Jalankan Manual (Opsional)
```bash
set -a && source .env && set +a
.venv/bin/uvicorn Web.server:app --host "$HOST" --port "$PORT" --proxy-headers
```
Tekan `Ctrl+C` setelah dipastikan jalan tanpa error.

## 6. Service `systemd` (Auto-Restart & Jalan di Background)
Buat `/etc/systemd/system/live-streamlink-web.service` (sesuaikan `User` dan path repo):
```ini
[Unit]
Description=Live StreamlinkV2 Web Dashboard
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=ubuntu
WorkingDirectory=/home/ubuntu/Live_StreamlinkV2
EnvironmentFile=/home/ubuntu/Live_StreamlinkV2/.env
ExecStart=/home/ubuntu/Live_StreamlinkV2/.venv/bin/uvicorn Web.server:app --host ${HOST} --port ${PORT} --proxy-headers
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
```
Aktifkan dan jalankan:
```bash
sudo systemctl daemon-reload
sudo systemctl enable --now live-streamlink-web
sudo systemctl status live-streamlink-web
```

## 7. Ingress Cloudflare Tunnel (Shared dengan 9router)
Tambahkan satu rule pada config `cloudflared` yang sudah ada (ganti domain & port sesuai VPS):
```yaml
ingress:
  - hostname: stream.domainkamu.com
    service: http://127.0.0.1:8000
  # rule 9router dan service lain tetap di sini
  - service: http_status:404
```
Validasi config, restart `cloudflared`, lalu cek endpoint lokal:
```bash
cloudflared tunnel ingress validate
sudo systemctl restart cloudflared
curl -I http://127.0.0.1:8000/api/status
```
Expected: `HTTP/1.1 401 Unauthorized` saat `APP_PASSWORD_HASH` aktif (tanda auth berjalan).

Catatan keamanan: Cloudflare Zero Trust belum aktif, jadi wajib gunakan password kuat (>= 12 karakter) pada `APP_PASSWORD_HASH`.

## 8. Update & Monitoring
Update kode (reinstall pip hanya jika `requirements-web.txt` berubah):
```bash
cd /home/ubuntu/Live_StreamlinkV2
git pull
.venv/bin/pip install --no-cache-dir -r requirements-web.txt
sudo systemctl restart live-streamlink-web
```
Cek log dan sisa disk VPS:
```bash
sudo journalctl -u live-streamlink-web -n 50 --no-pager
df -h /
```
