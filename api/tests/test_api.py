"""Unit tests: no database or cache needed (fakes replace them)."""
from __future__ import annotations

import importlib
from contextlib import contextmanager

import pytest
import valkey
from fastapi.testclient import TestClient


class FakeCursor:
    def __init__(self, rows):
        self.rows = rows

    def execute(self, *_a, **_k):
        return self

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return self.rows


class FakeConn:
    def __init__(self, rows):
        self.rows = rows

    def execute(self, *_a, **_k):
        return FakeCursor(self.rows)

    def cursor(self, **_k):
        return FakeCursor(self.rows)


class FakePool:
    def __init__(self, rows=None, fail=False):
        self.rows, self.fail = rows or [], fail

    @contextmanager
    def connection(self):
        if self.fail:
            raise RuntimeError("db down")
        yield FakeConn(self.rows)

    def open(self, **_k):
        pass

    def close(self):
        pass


class FakeCache:
    def __init__(self, fail=False):
        self.fail, self.queue = fail, []

    def ping(self):
        if self.fail:
            raise valkey.exceptions.ConnectionError("cache down")
        return True

    def get(self, _k):
        return None

    def set(self, *_a, **_k):
        return True

    def lpush(self, _k, v):
        self.queue.append(v)


@pytest.fixture
def load(monkeypatch):
    def _load(env=None, rows=None, db_fail=False, cache_fail=False):
        for k, v in (env or {}).items():
            monkeypatch.setenv(k, v)
        from app import main
        main = importlib.reload(main)
        monkeypatch.setattr(main, "pool", FakePool(rows, db_fail))
        monkeypatch.setattr(main, "cache", FakeCache(cache_fail))
        return main, TestClient(main.app)
    return _load


def test_healthz_ignores_dependencies(load):
    _, client = load(db_fail=True, cache_fail=True)
    r = client.get("/healthz")
    assert r.status_code == 200 and r.json() == {"status": "ok"}
    assert r.headers["X-Served-By"]


def test_readyz_ok(load):
    _, client = load(rows=[(2,)])
    r = client.get("/readyz")
    assert r.status_code == 200, r.text
    assert r.json()["checks"] == {"db": "ok", "cache": "ok"}


@pytest.mark.parametrize("db_fail,cache_fail,bad", [(True, False, "db"), (False, True, "cache")])
def test_readyz_503_when_a_dependency_is_down(load, db_fail, cache_fail, bad):
    _, client = load(rows=[(2,)], db_fail=db_fail, cache_fail=cache_fail)
    r = client.get("/readyz")
    assert r.status_code == 503
    assert r.json()["checks"][bad].startswith("error")


def test_readyz_503_before_migrations(load):
    _, client = load(rows=[(None,)])
    r = client.get("/readyz")
    assert r.status_code == 503
    assert "required" in r.json()["checks"]["db"]


def test_version_reports_app_version(load):
    _, client = load(env={"APP_VERSION": "1.2.3"})
    assert client.get("/version").json()["version"] == "1.2.3"


def test_chaos_absent_by_default(load):
    _, client = load(env={"CHAOS_ENABLED": "false"})
    assert client.post("/chaos/leak").status_code == 404


def test_chaos_leak_when_enabled(load):
    _, client = load(env={"CHAOS_ENABLED": "true"})
    r = client.post("/chaos/leak?mb=1")
    assert r.status_code == 200 and r.json()["held_mb"] >= 1


def test_order_validation(load):
    _, client = load(rows=[(1,)])
    assert client.post("/api/orders", json={"event_id": 1, "quantity": 0, "email": "a@b.c"}).status_code == 422
    assert client.post("/api/orders", json={"event_id": 1, "quantity": 2, "email": "nope"}).status_code == 422


def test_order_is_queued(load):
    main, client = load(rows=[(1,)])
    r = client.post("/api/orders", json={"event_id": 1, "quantity": 2, "email": "a@b.c"})
    assert r.status_code == 202, r.text
    assert main.cache.queue == [r.json()["id"]]


def test_password_file_wins(tmp_path, monkeypatch):
    secret = tmp_path / "pw"
    secret.write_text("from-file\n")
    monkeypatch.setenv("DB_PASSWORD", "from-env")
    monkeypatch.setenv("DB_PASSWORD_FILE", str(secret))
    from app import config
    assert config.load().db_password == "from-file"
