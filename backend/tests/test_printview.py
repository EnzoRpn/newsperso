"""Tests de la vue imprimable (PDF navigateur) d'une édition."""

from fastapi.testclient import TestClient


def _client(tmp_path):
    from app import main
    from app.config import Config

    main.config = Config(
        data_dir=tmp_path, generate_on_startup=False, tape_on_startup=False
    )
    return TestClient(main.app)


def _edition(tmp_path):
    from app.database import init_db, save_edition
    from app.llm import Digest, DigestItem

    init_db(tmp_path / "newsperso.db")
    digest = Digest(
        headline="Journée dense sur la scène internationale.",
        essential=["Point un.", "Point deux."],
        items=[
            DigestItem(
                topic="Économie",
                title="BCE : nouvelles tensions sur les taux",
                summary="La BCE a signalé des tensions.",
                region="Europe",
                source_name="Le Monde",
                source_url="https://example.com/bce",
            )
        ],
        explain_title="Qu'est-ce qu'un taux directeur ?",
        explain_body="Le taux auquel une banque centrale prête aux banques.",
    )
    edition_id = save_edition(
        tmp_path / "newsperso.db",
        digest,
        "# Markdown",
        "ollama",
        "llama3.2:3b",
        indicators=[
            {
                "symbol": "USD",
                "label": "Dollar US (EUR/USD)",
                "kind": "change",
                "value": 1.0801,
                "change_pct": 0.01,
                "source": "BCE (Frankfurter)",
            }
        ],
        agenda=[
            {
                "title": "Federal Funds Rate",
                "country": "USD",
                "impact": "High",
                "when": "2030-01-15T19:00:00+01:00",
                "day_offset": 0,
            }
        ],
    )
    return edition_id


def test_print_view_renders_edition(tmp_path) -> None:
    edition_id = _edition(tmp_path)
    with _client(tmp_path) as client:
        response = client.get(f"/api/editions/{edition_id}/print")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    body = response.text
    assert "Journée dense" in body
    assert "BCE : nouvelles tensions" in body
    assert "Marchés" in body and "Frankfurter" in body
    assert "Federal Funds Rate" in body
    assert "Enregistrer au format PDF" in body
    assert "window.print()" in body
    # échappement HTML des contenus
    assert "<script>alert" not in body


def test_print_view_unknown_edition(tmp_path) -> None:
    with _client(tmp_path) as client:
        response = client.get("/api/editions/999/print")
    assert response.status_code == 404
