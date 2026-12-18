from __future__ import annotations

from tests.helpers import setup_admin, write_headers


def test_initial_status_and_management_routes_require_auth(client):
    assert client.get("/api/auth/status").json() == {"setup_required": True}
    for path in (
        "/api/auth/session",
        "/api/dashboard",
        "/api/accounts",
        "/api/history",
        "/api/scheduler",
        "/api/notifications/settings",
        "/api/system/status",
    ):
        response = client.get(path)
        assert response.status_code == 401, path
        assert response.json()["error"]["code"] == "AUTH_REQUIRED"


def test_setup_cookie_csrf_and_logout(client):
    empty = client.post("/api/auth/setup", json={"password": ""})
    assert empty.status_code == 422
    assert empty.json()["error"]["code"] == "VALIDATION_ERROR"

    setup = client.post("/api/auth/setup", json={"password": "1"})
    assert setup.status_code == 200
    csrf = setup.json()["csrf_token"]
    cookie_header = setup.headers.get("set-cookie", "")
    assert "sim_monitor_session=" in cookie_header
    assert "HttpOnly" in cookie_header
    assert "SameSite=strict" in cookie_header.lower() or "samesite=strict" in cookie_header.lower()

    session = client.get("/api/auth/session")
    assert session.status_code == 200
    assert session.json()["csrf_token"] == csrf

    no_csrf = client.post("/api/accounts/999/delete")
    assert no_csrf.status_code == 403
    assert no_csrf.json()["error"]["code"] == "CSRF_INVALID"

    with_csrf = client.post("/api/accounts/999/delete", headers=write_headers(csrf))
    assert with_csrf.status_code == 404
    assert with_csrf.json()["error"]["code"] == "ACCOUNT_NOT_FOUND"

    logout = client.post("/api/auth/logout", headers=write_headers(csrf))
    assert logout.status_code == 200
    assert client.get("/api/auth/session").status_code == 401

    wrong = client.post("/api/auth/login", json={"password": "wrong-password"})
    assert wrong.status_code == 401
    login = client.post("/api/auth/login", json={"password": "1"})
    assert login.status_code == 200


def test_login_lockout_over_api(client):
    csrf = setup_admin(client)
    assert client.post("/api/auth/logout", headers=write_headers(csrf)).status_code == 200
    for _ in range(4):
        response = client.post("/api/auth/login", json={"password": "wrong-password"})
        assert response.status_code == 401
    locked = client.post("/api/auth/login", json={"password": "wrong-password"})
    assert locked.status_code == 429
    assert locked.json()["error"]["code"] == "LOGIN_LOCKED"
    still_locked = client.post("/api/auth/login", json={"password": "password123"})
    assert still_locked.status_code == 429


def test_change_password_rotates_session(client):
    csrf = setup_admin(client)
    bad = client.post(
        "/api/auth/change-password",
        json={"current_password": "wrong", "new_password": "2"},
        headers=write_headers(csrf),
    )
    assert bad.status_code == 400
    assert bad.json()["error"]["code"] == "CURRENT_PASSWORD_INVALID"

    changed = client.post(
        "/api/auth/change-password",
        json={"current_password": "password123", "new_password": "2"},
        headers=write_headers(csrf),
    )
    assert changed.status_code == 200
    new_csrf = changed.json()["csrf_token"]
    assert new_csrf != csrf
    assert client.get("/api/auth/session").status_code == 200
    assert client.post("/api/auth/logout", headers=write_headers(new_csrf)).status_code == 200
    assert client.post("/api/auth/login", json={"password": "password123"}).status_code == 401
    assert client.post("/api/auth/login", json={"password": "2"}).status_code == 200


def test_security_headers_and_health(client):
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    assert health.headers["X-Content-Type-Options"] == "nosniff"
    assert health.headers["X-Frame-Options"] == "DENY"
    assert "default-src 'self'" in health.headers["Content-Security-Policy"]
    status = client.get("/api/auth/status")
    assert status.headers["Cache-Control"] == "no-store"
