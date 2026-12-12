"""Tests du QR code généré localement."""

from fastapi.testclient import TestClient


def _client(tmp_path):
    from app import main
    from app.config import Config

    main.config = Config(
        data_dir=tmp_path, generate_on_startup=False, tape_on_startup=False
    )
    return TestClient(main.app)


def test_qr_returns_svg(tmp_path) -> None:
    with _client(tmp_path) as client:
        response = client.get("/api/qr", params={"data": "https://example.com/article"})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/svg+xml")
    assert "<svg" in response.text
    assert "path" in response.text


def test_qr_rejects_non_url(tmp_path) -> None:
    with _client(tmp_path) as client:
        response = client.get("/api/qr", params={"data": "javascript:alert(1)"})
    assert response.status_code == 400


def test_qr_rejects_too_long(tmp_path) -> None:
    with _client(tmp_path) as client:
        response = client.get(
            "/api/qr", params={"data": "https://example.com/" + "a" * 600}
        )
    assert response.status_code == 400
