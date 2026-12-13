"""Tests for /api/version, build ID resolution, and SPA index.html caching."""

from fastapi.testclient import TestClient

from backend import changelog, main


def test_version_endpoint_returns_no_store_and_build_id(monkeypatch):
    monkeypatch.setenv("EXPENSE_TRACKER_BUILD_ID", "20261213T070000Z")
    client = TestClient(main.app)

    res = client.get("/api/version")
    assert res.status_code == 200
    assert res.headers.get("cache-control") == "no-store"
    body = res.json()
    assert body["version"] == changelog.APP_VERSION
    assert body["build_id"] == "20261213T070000Z"
    assert body["latest_title"] == changelog.CHANGELOG[0]["title"]


def test_get_build_id_reads_build_id_file(tmp_path, monkeypatch):
    monkeypatch.delenv("EXPENSE_TRACKER_BUILD_ID", raising=False)
    build_file = tmp_path / ".build_id"
    build_file.write_text("img-build-42\n", encoding="utf-8")
    monkeypatch.setattr(changelog, "_BUILD_ID_FILE", str(build_file))

    assert changelog.get_build_id() == "img-build-42"


def test_serve_spa_disables_caching_for_index_html(tmp_path, monkeypatch):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html><body>app</body></html>", encoding="utf-8")
    monkeypatch.setattr(main, "FRONTEND_DIST", str(dist))

    client = TestClient(main.app)
    res = client.get("/")
    assert res.status_code == 200
    assert "no-store" in res.headers.get("cache-control", "")
