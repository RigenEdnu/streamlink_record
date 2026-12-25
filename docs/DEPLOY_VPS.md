# Panduan Deploy VPS & Cloudflare Tunnel (Live_StreamlinkV2 Web)

## 1. Install Hemat Disk
Jalankan di root repo pada VPS:
```bash
bash scripts/install-vps.sh
```

## 2. Generate Password Hash (Wajib Sebelum Publik)
```bash
.venv/bin/python -m Web.auth
```
Salin baris `APP_PASSWORD_HASH=...` ke `.env` (jangan pernah commit `.env` ke Git).

## 3. Contoh `.env`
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

## 4. Jalankan Server (Bind Localhost Saja)
```bash
set -a && source .env && set +a
.venv/bin/uvicorn Web.server:app --host "$HOST" --port "$PORT" --proxy-headers
```

## 5. Ingress Cloudflare Tunnel (Shared dengan 9router)
Tambahkan satu rule pada config `cloudflared` yang sudah ada (ganti domain & port sesuai VPS):
```yaml
ingress:
  - hostname: stream.domainkamu.com
    service: http://127.0.0.1:8000
  # rule 9router dan service lain tetap di sini
  - service: http_status:404
```
Catatan keamanan: Cloudflare Zero Trust belum aktif, jadi wajib gunakan password kuat (>= 12 karakter) pada `APP_PASSWORD_HASH`.
