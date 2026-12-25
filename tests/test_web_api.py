from fastapi.testclient import TestClient
from Web import auth, server


def test_status_requires_auth_when_password_hash_set(monkeypatch):
    h = auth.hash_password("RahasiaBanget!23", iterations=10_000)
    monkeypatch.setenv("APP_USER", "admin")
    monkeypatch.setenv("APP_PASSWORD_HASH", h)
    client = TestClient(server.app)
    assert client.get("/api/status").status_code == 401
    r = client.get("/api/status", auth=("admin", "RahasiaBanget!23"))
    assert r.status_code == 200
    assert "state_key" in r.json()


def test_start_blocked_when_disk_low(monkeypatch):
    monkeypatch.delenv("APP_PASSWORD_HASH", raising=False)
    monkeypatch.setenv("MIN_FREE_DISK_GB", "1.5")
    monkeypatch.setattr(server.recorder, "is_active", lambda: False)
    monkeypatch.setattr(server.recorder, "get_statistics", lambda: {"disk_free_gb": 0.8})
    client = TestClient(server.app)
    r = client.post("/api/record/start", json={
        "mode": "live",
        "url": "https://kick.com/rezaauditore",
        "quality": "480p",
        "output_format": "mp4",
    })
    assert r.status_code == 507


def test_start_blocked_when_job_active(monkeypatch):
    monkeypatch.delenv("APP_PASSWORD_HASH", raising=False)
    monkeypatch.setattr(server.recorder, "is_active", lambda: True)
    client = TestClient(server.app)
    r = client.post("/api/record/start", json={
        "mode": "live",
        "url": "https://kick.com/rezaauditore",
        "quality": "480p",
        "output_format": "mp4",
    })
    assert r.status_code == 409


def test_start_rejects_invalid_url(monkeypatch):
    monkeypatch.delenv("APP_PASSWORD_HASH", raising=False)
    monkeypatch.setattr(server.recorder, "is_active", lambda: False)
    client = TestClient(server.app)
    r = client.post("/api/record/start", json={
        "mode": "live",
        "url": "file:///etc/passwd",
        "quality": "480p",
        "output_format": "mp4",
    })
    assert r.status_code == 400
