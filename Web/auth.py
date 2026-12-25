import getpass
import hashlib
import hmac
import os
import secrets
import threading
import time
from typing import Optional

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPBasic, HTTPBasicCredentials

security = HTTPBasic(auto_error=False)


def hash_password(password: str, iterations: int = 200_000) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"pbkdf2_sha256${iterations}${salt.hex()}${dk.hex()}"


def verify_password(password: str, encoded_hash: str) -> bool:
    if not encoded_hash:
        return False
    parts = encoded_hash.split("$")
    if len(parts) != 4 or parts[0] != "pbkdf2_sha256":
        return False
    try:
        iterations = int(parts[1])
        salt = bytes.fromhex(parts[2])
        expected_hex = parts[3]
        if iterations <= 0 or not salt or not expected_hex:
            return False
    except ValueError:
        return False

    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(dk.hex(), expected_hex)


class RateLimiter:
    def __init__(self, max_attempts: int = 5, window_seconds: int = 300):
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self._lock = threading.Lock()
        self._attempts: dict[str, list[float]] = {}

    def _prune(self, key: str, now: float) -> list[float]:
        cutoff = now - self.window_seconds
        recent = [ts for ts in self._attempts.get(key, []) if ts >= cutoff]
        if recent:
            self._attempts[key] = recent
        else:
            self._attempts.pop(key, None)
        return recent

    def is_blocked(self, key: str) -> bool:
        with self._lock:
            recent = self._prune(key, time.time())
            return len(recent) >= self.max_attempts

    def record_failure(self, key: str) -> None:
        with self._lock:
            now = time.time()
            recent = self._prune(key, now)
            recent.append(now)
            self._attempts[key] = recent

    def reset(self, key: str) -> None:
        with self._lock:
            self._attempts.pop(key, None)


_limiter = RateLimiter(max_attempts=5, window_seconds=300)


def get_client_ip(request: Request) -> str:
    cf_ip = request.headers.get("cf-connecting-ip", "").strip()
    if cf_ip:
        return cf_ip
    xff = request.headers.get("x-forwarded-for", "").strip()
    if xff:
        return xff.split(",")[0].strip()
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def require_auth(
    request: Request,
    credentials: Optional[HTTPBasicCredentials] = Depends(security),
) -> str:
    expected_hash = os.getenv("APP_PASSWORD_HASH", "").strip()
    if not expected_hash:
        return "anonymous"

    ip = get_client_ip(request)
    if _limiter.is_blocked(ip):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Terlalu banyak percobaan login gagal. Coba lagi nanti.",
        )

    expected_user = os.getenv("APP_USER", "admin")
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Autentikasi diperlukan.",
            headers={"WWW-Authenticate": "Basic"},
        )

    user_ok = hmac.compare_digest(credentials.username, expected_user)
    pass_ok = verify_password(credentials.password, expected_hash)
    if not (user_ok and pass_ok):
        _limiter.record_failure(ip)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Kredensial tidak valid.",
            headers={"WWW-Authenticate": "Basic"},
        )

    _limiter.reset(ip)
    return credentials.username


if __name__ == "__main__":
    pw = getpass.getpass("Masukkan password baru (min 12 karakter disarankan): ")
    if not pw:
        raise SystemExit("Password tidak boleh kosong.")
    print(f"APP_PASSWORD_HASH={hash_password(pw)}")
