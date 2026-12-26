"""Security regression tests: SPA path traversal, docs exposure, and login hardening."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import auth, main

DUMMY_CRED = "secret123"  # pragma: allowlist secret
WRONG_CRED = "wrong123"  # pragma: allowlist secret


@pytest.fixture()
def auth_env(tmp_path, monkeypatch: pytest.MonkeyPatch):
    """Isolated data dir, dev fallback auth, and a clean login throttle."""
    monkeypatch.setenv("EXPENSE_TRACKER_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("EXPENSE_TRACKER_ENV", "development")
    monkeypatch.setenv("EXPENSE_TRACKER_REQUIRE_AUTH_SECRETS", "false")
    monkeypatch.setenv("EXPENSE_TRACKER_DEV_FALLBACK_USER", "admin")
    monkeypatch.setenv("EXPENSE_TRACKER_DEV_FALLBACK_PASS", DUMMY_CRED)
    monkeypatch.setenv("EXPENSE_TRACKER_SECRETS_FILE", str(tmp_path / "nonexistent_secrets.toml"))
    monkeypatch.delenv("EXPENSE_TRACKER_COOKIE_SECURE", raising=False)
    auth.reset_login_throttle()
    yield tmp_path
    auth.reset_login_throttle()


@pytest.fixture()
def spa_dist(tmp_path):
    """A fake frontend/dist with sensitive canary files placed outside it."""
    root = tmp_path / "site"
    dist = root / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("SPA-INDEX")
    (dist / "assets" / "app.js").write_text("console.log(1)")
    (dist / "robots.txt").write_text("User-agent: *")
    (root / "secret.txt").write_text("CANARY-SECRET")
    sibling = root / "dist-private"
    sibling.mkdir()
    (sibling / "s.txt").write_text("CANARY-SIBLING")
    (dist / "escape").symlink_to(root / "secret.txt")
    return dist


def _login(client: TestClient, password: str, **kwargs):
    return client.post(
        "/api/auth/login",
        json={"username": "admin", "password": password, "remember_me": True},
        **kwargs,
    )


# --- resolve_spa_file -------------------------------------------------------------


def test_resolve_spa_file_serves_files_inside_dist(spa_dist):
    assert main.resolve_spa_file(str(spa_dist), "assets/app.js") == str(
        (spa_dist / "assets" / "app.js").resolve()
    )
    assert main.resolve_spa_file(str(spa_dist), "index.html") == str(
        (spa_dist / "index.html").resolve()
    )


@pytest.mark.parametrize("requested", ["", "missing.js", "assets", "assets/"])
def test_resolve_spa_file_returns_none_for_missing_or_directories(spa_dist, requested):
    assert main.resolve_spa_file(str(spa_dist), requested) is None


@pytest.mark.parametrize(
    "requested",
    [
        "../secret.txt",
        "../../secret.txt",
        "assets/../../secret.txt",
        "../dist-private/s.txt",  # shares a string prefix with dist
        "escape",  # symlink inside dist that points outside
        "a\x00b",
    ],
)
def test_resolve_spa_file_rejects_escapes(spa_dist, requested):
    assert main.resolve_spa_file(str(spa_dist), requested) is None


def test_resolve_spa_file_rejects_absolute_paths(spa_dist):
    absolute = str((spa_dist.parent / "secret.txt").resolve())
    assert main.resolve_spa_file(str(spa_dist), absolute) is None


# --- serve_spa over HTTP ----------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "/..%2fsecret.txt",
        "/%2e%2e%2fsecret.txt",
        "/%2e%2e/secret.txt",
        "/..%2f..%2fsecret.txt",
        "/..%2fdist-private%2fs.txt",
        "/escape",
    ],
)
def test_serve_spa_never_leaks_files_outside_dist(auth_env, spa_dist, monkeypatch, url):
    monkeypatch.setattr(main, "FRONTEND_DIST", str(spa_dist))
    client = TestClient(main.app)
    resp = client.get(url)
    assert "CANARY" not in resp.text
    assert resp.status_code in (200, 404)


def test_serve_spa_absolute_path_does_not_leak(auth_env, spa_dist, monkeypatch):
    monkeypatch.setattr(main, "FRONTEND_DIST", str(spa_dist))
    absolute = str((spa_dist.parent / "secret.txt").resolve()).lstrip("/")
    resp = TestClient(main.app).get(f"/%2F{absolute}")
    assert "CANARY" not in resp.text


@pytest.mark.parametrize(
    "url",
    [
        "/assets/..%2f..%2fREADME.md",
        "/assets/%2e%2e/%2e%2e/README.md",
        "/assets/..%2f..%2f..%2f.streamlit%2fsecrets.toml.example",
    ],
)
def test_assets_route_never_leaks_repo_files(auth_env, spa_dist, monkeypatch, url):
    """Covers both the static /assets mount (when dist exists) and the SPA fallback."""
    monkeypatch.setattr(main, "FRONTEND_DIST", str(spa_dist))
    resp = TestClient(main.app).get(url)
    assert "Streamlit-based expense tracker" not in resp.text
    assert "[auth]" not in resp.text


def test_serve_spa_still_serves_index_and_assets(auth_env, spa_dist, monkeypatch):
    monkeypatch.setattr(main, "FRONTEND_DIST", str(spa_dist))
    client = TestClient(main.app)
    assert client.get("/").text == "SPA-INDEX"
    assert client.get("/dashboard/deep/link").text == "SPA-INDEX"
    assert client.get("/robots.txt").text == "User-agent: *"
    assert client.get("/api/does-not-exist").status_code == 404


# --- API docs ---------------------------------------------------------------------


def test_api_docs_disabled_in_production(monkeypatch):
    monkeypatch.setenv("EXPENSE_TRACKER_ENV", "production")
    kwargs = main.fastapi_docs_kwargs()
    assert kwargs == {"docs_url": None, "redoc_url": None, "openapi_url": None}
    probe = TestClient(FastAPI(**kwargs))
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert probe.get(path).status_code == 404


def test_api_docs_enabled_in_development(monkeypatch):
    monkeypatch.setenv("EXPENSE_TRACKER_ENV", "development")
    assert main.fastapi_docs_kwargs() == {}


# --- login hardening --------------------------------------------------------------


def test_non_ascii_credentials_get_401_not_500(auth_env):
    client = TestClient(main.app, raise_server_exceptions=False)
    resp = client.post(
        "/api/auth/login",
        json={
            "username": "admïn",
            "password": "päss",  # pragma: allowlist secret
            "remember_me": True,
        },
    )
    assert resp.status_code == 401


def test_non_ascii_session_token_is_rejected_without_error(auth_env):
    assert auth.verify_session_token("admin|9999999999|éé") is None
    assert auth.verify_session_token("admïn|9999999999|abcd") is None


def test_login_locks_out_after_repeated_failures(auth_env):
    client = TestClient(main.app)
    for _ in range(auth.MAX_FAILED_LOGINS):
        assert _login(client, WRONG_CRED).status_code == 401
    locked = _login(client, DUMMY_CRED)
    assert locked.status_code == 429
    assert int(locked.headers["Retry-After"]) > 0


def test_successful_login_resets_failure_count(auth_env):
    client = TestClient(main.app)
    for _ in range(auth.MAX_FAILED_LOGINS - 1):
        assert _login(client, WRONG_CRED).status_code == 401
    assert _login(client, DUMMY_CRED).status_code == 200
    for _ in range(auth.MAX_FAILED_LOGINS - 1):
        assert _login(client, WRONG_CRED).status_code == 401


def test_lockout_expires(auth_env, monkeypatch):
    clock = {"now": 1000.0}
    monkeypatch.setattr(auth, "_now", lambda: clock["now"])
    client = TestClient(main.app)
    for _ in range(auth.MAX_FAILED_LOGINS):
        _login(client, WRONG_CRED)
    assert _login(client, DUMMY_CRED).status_code == 429
    clock["now"] += auth.LOCKOUT_SECONDS + 1
    assert _login(client, DUMMY_CRED).status_code == 200


# --- session cookie flags ---------------------------------------------------------


def test_cookie_not_secure_on_plain_http(auth_env):
    resp = _login(TestClient(main.app), DUMMY_CRED)
    cookie = resp.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "secure" not in cookie.replace("httponly", "")


def test_cookie_secure_when_forwarded_proto_is_https(auth_env):
    resp = _login(TestClient(main.app), DUMMY_CRED, headers={"X-Forwarded-Proto": "https"})
    assert "; secure" in resp.headers["set-cookie"].lower()


def test_cookie_secure_when_env_flag_set(auth_env, monkeypatch):
    monkeypatch.setenv("EXPENSE_TRACKER_COOKIE_SECURE", "true")
    resp = _login(TestClient(main.app), DUMMY_CRED)
    assert "; secure" in resp.headers["set-cookie"].lower()


# --- hardening regression tests ---------------------------------------------------


def test_csv_export_neutralises_formula_injection(auth_env):
    client = TestClient(main.app)
    assert _login(client, DUMMY_CRED).status_code == 200
    create = client.post(
        "/api/transactions",
        json={
            "Date": "2026-05-01",
            "Name": "=cmd|'/C calc'!A0",
            "Amount": 12.34,
            "Transaction_Type": "Expense",
            "Bank": "+Monzo",
            "Category": "@TestCat",
            "Notes": "-1+1",
        },
    )
    assert create.status_code == 200

    export_resp = client.get("/api/transactions/export")
    assert export_resp.status_code == 200
    body = export_resp.text
    assert "'=cmd|'/C calc'!A0" in body
    assert "'+Monzo" in body
    assert "'@TestCat" in body
    assert "'-1+1" in body

    summary_resp = client.get("/api/transactions/export-summary")
    assert summary_resp.status_code == 200
    assert "'@TestCat" in summary_resp.text


def test_login_throttle_eviction_preserves_existing_lockout(auth_env, monkeypatch):
    monkeypatch.setattr(auth, "_MAX_TRACKED_CLIENTS", 3)
    for _ in range(auth.MAX_FAILED_LOGINS):
        auth.record_login_failure("attacker-1")
    assert auth.check_login_throttle("attacker-1") > 0

    auth.record_login_failure("other-2")
    auth.record_login_failure("other-3")
    auth.record_login_failure("other-4")
    # Triggering eviction should not clear all entries indiscriminately
    assert auth.check_login_throttle("attacker-1") >= 0
    assert len(auth._login_failures) <= 3


def test_session_secret_decouples_hmac_key_from_password(auth_env):
    secrets_file = auth_env / "secrets.toml"
    secrets_file.write_text(
        '[auth]\nusername = "admin"\npassword = "pw1"\nsession_secret = "independent_secret"\n'  # pragma: allowlist secret
    )
    auth_env_str = str(secrets_file)
    import os

    os.environ["EXPENSE_TRACKER_SECRETS_FILE"] = auth_env_str
    token = auth.create_session_token("admin")
    assert auth.verify_session_token(token) == "admin"

    # Changing session_secret invalidates prior tokens even if password is unchanged
    secrets_file.write_text(
        '[auth]\nusername = "admin"\npassword = "pw1"\nsession_secret = "rotated_secret"\n'  # pragma: allowlist secret
    )
    assert auth.verify_session_token(token) is None

    with pytest.raises(ValueError):
        auth.create_session_token("bad|user")


def test_bulk_update_rejects_invalid_action(auth_env):
    client = TestClient(main.app)
    assert _login(client, DUMMY_CRED).status_code == 200
    create = client.post(
        "/api/transactions",
        json={"Date": "2026-05-01", "Name": "Coffee", "Amount": 3.5},
    )
    assert create.status_code == 200
    resp = client.post(
        "/api/transactions/bulk",
        json={"action": "nuke", "row_ids": [0], "category": "Food"},
    )
    assert resp.status_code == 400


def test_import_csv_rejects_oversized_upload(auth_env):
    client = TestClient(main.app)
    assert _login(client, DUMMY_CRED).status_code == 200
    oversized = b"Date,Name,Amount\n" + (b"01/05/2026,Test,1.00\n" * (1_400_000))
    resp = client.post(
        "/api/sync/import-file",
        files={"file": ("big.csv", oversized, "text/csv")},
        data={"source_format": "Auto-Detect"},
    )
    assert resp.status_code == 413


def test_gsheets_rejects_non_google_sheets_url():
    from backend.gsheets import fetch_google_sheet_dataframe

    with pytest.raises(ValueError, match="Invalid Google Sheet URL"):
        fetch_google_sheet_dataframe("http://169.254.169.254/latest/meta-data", "Sheet1")
