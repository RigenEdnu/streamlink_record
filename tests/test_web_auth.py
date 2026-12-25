from Web.auth import hash_password, verify_password, RateLimiter


def test_hash_and_verify_roundtrip():
    h = hash_password("SangatKuat123!@#", iterations=10_000)
    assert h.startswith("pbkdf2_sha256$10000$")
    assert verify_password("SangatKuat123!@#", h) is True
    assert verify_password("salah", h) is False


def test_verify_malformed_hash_fails_closed():
    assert verify_password("apaaja", "") is False
    assert verify_password("apaaja", "bukan-hash-valid") is False
    assert verify_password("apaaja", "md5$10$aa$bb") is False


def test_rate_limiter_blocks_after_max_attempts():
    rl = RateLimiter(max_attempts=3, window_seconds=60)
    ip = "203.0.113.10"
    assert rl.is_blocked(ip) is False
    rl.record_failure(ip)
    rl.record_failure(ip)
    assert rl.is_blocked(ip) is False
    rl.record_failure(ip)
    assert rl.is_blocked(ip) is True
    rl.reset(ip)
    assert rl.is_blocked(ip) is False
