"""Tests de la synthèse LLM (Ollama et API Mistral)."""

import json

import httpx
import pytest
from app.llm import (
    LLMAuthError,
    build_prompt,
    develop_article,
    extract_json,
    parse_digest,
    summarize,
)


def _client_factory(transport: httpx.MockTransport):
    real = httpx.AsyncClient

    def factory(**kwargs):
        return real(transport=transport, **kwargs)

    return factory


VALID_DIGEST = {
    "headline": "Journée dense sur la scène internationale.",
    "essential": ["Point un.", "Point deux.", "Point trois."],
    "items": [
        {
            "topic": "Économie",
            "title": "BCE : nouvelles tensions sur les taux",
            "summary": "La BCE a signalé des tensions sur les marchés.",
            "source_name": "Le Monde",
            "source_url": "https://example.com/bce",
        },
        {
            "topic": "Géopolitique & diplomatie",
            "title": "Sommet européen sur l'énergie",
            "summary": "Les dirigeants européens se réunissent à Bruxelles.",
            "source_name": "Le Figaro",
            "source_url": "https://example.com/sommet",
            "region": "Europe",
        },
        {
            "topic": "Conflits & sécurité",
            "title": "Cessez-le-feu prolongé au Proche-Orient",
            "summary": "La trêve a été respectée pendant 48 heures.",
            "source_name": "BBC News",
            "source_url": "https://example.com/treve",
        },
        {
            "topic": "Politique",
            "title": "Remaniement annoncé à Paris",
            "summary": "Le gouvernement français annonce des ajustements.",
            "source_name": "Le Monde",
            "source_url": "https://example.com/remaniement",
            "region": "France",
        },
        {
            "topic": "Science, tech & climat",
            "title": "Nouveau record d'exportations de semi-conducteurs",
            "summary": "Les ventes de puces asiatiques atteignent un sommet.",
            "source_name": "Nikkei Asia",
            "source_url": "https://example.com/puces",
            "region": "Asie",
        },
        {
            "topic": "Économie",
            "title": "Resserrement monétaire en Amérique du Sud",
            "summary": "La banque centrale relève ses taux pour contenir l'inflation.",
            "source_name": "Buenos Aires Times",
            "source_url": "https://example.com/taux",
            "region": "Amériques",
        },
        {
            "topic": "Société",
            "title": "Canicule exceptionnelle en Australie",
            "summary": "Les températures dépassent les records saisonniers.",
            "source_name": "ABC News",
            "source_url": "https://example.com/canicule",
            "region": "Océanie",
        },
    ],
    "explain_title": "Qu'est-ce qu'un taux directeur ?",
    "explain_body": "Un taux directeur est le taux auquel une banque centrale prête aux banques.",
}


def test_extract_json_plain() -> None:
    assert extract_json(json.dumps(VALID_DIGEST)) == VALID_DIGEST


def test_extract_json_fenced() -> None:
    fenced = "```json\n" + json.dumps(VALID_DIGEST) + "\n```"
    assert extract_json(fenced) == VALID_DIGEST


def test_extract_json_with_surrounding_text() -> None:
    wrapped = "Voici le résultat :\n" + json.dumps(VALID_DIGEST) + "\nBonne journée !"
    assert extract_json(wrapped) == VALID_DIGEST


def test_parse_digest() -> None:
    digest = parse_digest(json.dumps(VALID_DIGEST))
    assert digest.headline.startswith("Journée dense")
    assert digest.items[0].source_url == "https://example.com/bce"


def test_build_prompt_contains_items_and_limit() -> None:
    prompt = build_prompt(["- source: X ; titre: Y"], max_items=7)
    assert "- source: X ; titre: Y" in prompt
    assert "7 informations" in prompt
    assert "Pour comprendre" in prompt


def _ollama_transport(content: str) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/chat"
        body = json.loads(request.content)
        assert body["format"] == "json"
        return httpx.Response(200, json={"message": {"content": content}})

    return httpx.MockTransport(handler)


def _mistral_transport(content: str, status: int = 200) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if status != 200:
            return httpx.Response(status)
        assert request.url.path == "/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer test-key"
        return httpx.Response(
            200, json={"choices": [{"message": {"content": content}}]}
        )

    return httpx.MockTransport(handler)


async def test_summarize_ollama(monkeypatch: pytest.MonkeyPatch) -> None:
    transport = _ollama_transport(json.dumps(VALID_DIGEST))
    monkeypatch.setattr(
        "app.llm.httpx.AsyncClient",
        _client_factory(transport),
    )
    digest = await summarize(
        ["- source: X ; titre: Y"], 5, provider="ollama", ollama_url="http://fake:11434"
    )
    assert digest.items[0].title == "BCE : nouvelles tensions sur les taux"


async def test_summarize_mistral(monkeypatch: pytest.MonkeyPatch) -> None:
    transport = _mistral_transport(json.dumps(VALID_DIGEST))
    monkeypatch.setattr(
        "app.llm.httpx.AsyncClient",
        _client_factory(transport),
    )
    digest = await summarize(
        ["- source: X ; titre: Y"],
        5,
        provider="mistral",
        mistral_api_key="test-key",
    )
    assert len(digest.essential) == 3


async def test_summarize_mistral_requires_key() -> None:
    with pytest.raises(LLMAuthError):
        await summarize(["- source: X"], 5, provider="mistral", mistral_api_key="")


async def test_summarize_rejects_auth_error(monkeypatch: pytest.MonkeyPatch) -> None:
    transport = _mistral_transport("", status=401)
    monkeypatch.setattr(
        "app.llm.httpx.AsyncClient",
        _client_factory(transport),
    )
    with pytest.raises(LLMAuthError):
        await summarize(
            ["- source: X"], 5, provider="mistral", mistral_api_key="test-key"
        )


async def test_summarize_retries_on_invalid_json(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        content = (
            "ceci n'est pas du json"
            if calls["count"] == 1
            else json.dumps(VALID_DIGEST)
        )
        return httpx.Response(200, json={"message": {"content": content}})

    monkeypatch.setattr(
        "app.llm.httpx.AsyncClient", _client_factory(httpx.MockTransport(handler))
    )
    digest = await summarize(["- source: X ; titre: Y"], 5, provider="ollama")
    assert calls["count"] == 2
    assert digest.headline.startswith("Journée dense")


def test_build_prompt_includes_recent_headlines() -> None:
    prompt = build_prompt(["- source: X"], 5, recent_headlines=["Titre hier"])
    assert "déjà parues" in prompt
    assert "Titre hier" in prompt


def test_build_prompt_without_recent_headlines() -> None:
    prompt = build_prompt(["- source: X"], 5)
    assert "déjà parues" not in prompt


async def test_summarize_raises_llm_error_after_second_invalid_json(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.llm import LLMError

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"message": {"content": "toujours pas du json"}}
        )

    monkeypatch.setattr(
        "app.llm.httpx.AsyncClient", _client_factory(httpx.MockTransport(handler))
    )
    with pytest.raises(LLMError):
        await summarize(["- source: X ; titre: Y"], 5, provider="ollama")


async def test_summarize_surfaces_provider_error_detail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.llm import LLMError

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            500, json={"error": "model 'mistral' not found, try pulling it first"}
        )

    monkeypatch.setattr(
        "app.llm.httpx.AsyncClient", _client_factory(httpx.MockTransport(handler))
    )
    with pytest.raises(LLMError) as exc_info:
        await summarize(["- source: X ; titre: Y"], 5, provider="ollama")
    assert "model 'mistral' not found" in str(exc_info.value)


def test_build_prompt_uses_custom_topics() -> None:
    prompt = build_prompt(["- source: X"], 5, topics=("Économie", "Sport"))
    assert "Économie ; Sport" in prompt


async def test_develop_article_ollama(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        assert "format" not in payload
        assert "journaliste" in payload["messages"][0]["content"]
        return httpx.Response(
            200,
            json={"message": {"content": "  Paragraphe un.\n\nParagraphe deux.  "}},
        )

    monkeypatch.setattr(
        "app.llm.httpx.AsyncClient", _client_factory(httpx.MockTransport(handler))
    )
    article = await develop_article(
        "BCE : tensions",
        "La BCE a signalé des tensions.",
        "Le Monde",
        "https://example.com/bce",
        "Dépêche complète du jour.",
        provider="ollama",
    )
    assert article == "Paragraphe un.\n\nParagraphe deux."


async def test_ollama_options_include_repeat_penalty_and_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(json.loads(request.content))
        return httpx.Response(
            200, json={"message": {"content": json.dumps(VALID_DIGEST)}}
        )

    monkeypatch.setattr(
        "app.llm.httpx.AsyncClient", _client_factory(httpx.MockTransport(handler))
    )
    from app.llm import NUM_CTX, REPEAT_PENALTY, summarize

    await summarize(["- source: X ; titre: Y"], 5, provider="ollama")
    options = captured["options"]
    assert options["repeat_penalty"] == REPEAT_PENALTY
    assert options["num_ctx"] == NUM_CTX


async def test_summarize_retries_once_on_llm_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] == 1:
            return httpx.Response(
                500,
                json={"error": "prediction aborted, token repeat limit reached"},
            )
        return httpx.Response(
            200, json={"message": {"content": json.dumps(VALID_DIGEST)}}
        )

    monkeypatch.setattr(
        "app.llm.httpx.AsyncClient", _client_factory(httpx.MockTransport(handler))
    )
    digest = await summarize(["- source: X ; titre: Y"], 5, provider="ollama")
    assert calls["count"] == 2
    assert digest.headline.startswith("Journée dense")


def test_parse_digest_with_region() -> None:
    payload = VALID_DIGEST | {"items": [VALID_DIGEST["items"][0] | {"region": "Asie"}]}
    digest = parse_digest(json.dumps(payload))
    assert digest.items[0].region == "Asie"


def test_parse_digest_without_region_defaults_to_monde() -> None:
    digest = parse_digest(json.dumps(VALID_DIGEST))
    assert digest.items[0].region == "Monde"


def _short_digest(count: int) -> dict:
    items = [
        {
            "topic": "Économie",
            "title": f"Info numéro {index}",
            "summary": "Résumé de l'information.",
            "source_name": "Le Monde",
            "source_url": f"https://example.com/info-{index}",
        }
        for index in range(1, count + 1)
    ]
    return VALID_DIGEST | {"items": items}


async def test_summarize_nudges_when_selection_too_short(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = {"count": 0}
    payloads = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        payloads.append(json.loads(request.content))
        content = (
            json.dumps(_short_digest(1))
            if calls["count"] == 1
            else json.dumps(VALID_DIGEST)
        )
        return httpx.Response(200, json={"message": {"content": content}})

    monkeypatch.setattr(
        "app.llm.httpx.AsyncClient", _client_factory(httpx.MockTransport(handler))
    )
    digest = await summarize(["- source: X ; titre: Y"], 5, provider="ollama")
    assert calls["count"] == 2
    assert "trop courte" in payloads[1]["messages"][1]["content"]
    assert len(digest.items) == len(VALID_DIGEST["items"])


async def test_summarize_keeps_longer_selection_after_nudge(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] == 1:
            return httpx.Response(
                200, json={"message": {"content": json.dumps(_short_digest(1))}}
            )
        return httpx.Response(
            200, json={"message": {"content": json.dumps(_short_digest(2))}}
        )

    monkeypatch.setattr(
        "app.llm.httpx.AsyncClient", _client_factory(httpx.MockTransport(handler))
    )
    digest = await summarize(["- source: X ; titre: Y"], 5, provider="ollama")
    assert len(digest.items) == 2


async def test_summarize_keeps_first_digest_when_nudge_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] == 1:
            return httpx.Response(
                200, json={"message": {"content": json.dumps(_short_digest(1))}}
            )
        return httpx.Response(500, json={"error": "erreur persistante"})

    monkeypatch.setattr(
        "app.llm.httpx.AsyncClient", _client_factory(httpx.MockTransport(handler))
    )
    digest = await summarize(["- source: X ; titre: Y"], 5, provider="ollama")
    assert calls["count"] == 3
    assert len(digest.items) == 1


async def test_summarize_no_nudge_when_selection_long_enough(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(
            200, json={"message": {"content": json.dumps(VALID_DIGEST)}}
        )

    monkeypatch.setattr(
        "app.llm.httpx.AsyncClient", _client_factory(httpx.MockTransport(handler))
    )
    digest = await summarize(["- source: X ; titre: Y"], 5, provider="ollama")
    assert calls["count"] == 1
    assert len(digest.items) == len(VALID_DIGEST["items"])


async def test_retry_uses_escalated_anti_loop_options(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.llm import RETRY_REPEAT_PENALTY, RETRY_TEMPERATURE

    calls: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        calls.append(payload["options"])
        if len(calls) == 1:
            return httpx.Response(
                500,
                json={"error": "prediction aborted, token repeat limit reached"},
            )
        return httpx.Response(
            200, json={"message": {"content": json.dumps(VALID_DIGEST)}}
        )

    monkeypatch.setattr(
        "app.llm.httpx.AsyncClient", _client_factory(httpx.MockTransport(handler))
    )
    digest = await summarize(["- source: X ; titre: Y"], 5, provider="ollama")
    assert len(calls) == 2
    assert calls[0]["repeat_penalty"] != RETRY_REPEAT_PENALTY
    assert calls[1]["repeat_penalty"] == RETRY_REPEAT_PENALTY
    assert calls[1]["temperature"] == RETRY_TEMPERATURE
    assert calls[1]["num_ctx"] == calls[0]["num_ctx"]
    assert digest.headline.startswith("Journée dense")


async def test_develop_article_retry_uses_escalated_options(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.llm import RETRY_REPEAT_PENALTY, RETRY_TEMPERATURE

    calls: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        calls.append(payload["options"])
        if len(calls) == 1:
            return httpx.Response(
                500, json={"error": "prediction aborted, token repeat limit reached"}
            )
        return httpx.Response(200, json={"message": {"content": "Article rédigé."}})

    monkeypatch.setattr(
        "app.llm.httpx.AsyncClient", _client_factory(httpx.MockTransport(handler))
    )
    article = await develop_article(
        "Titre",
        "Résumé.",
        "Le Monde",
        "https://example.com/a",
        "Contexte.",
        provider="ollama",
    )
    assert article == "Article rédigé."
    assert calls[1]["repeat_penalty"] == RETRY_REPEAT_PENALTY
    assert calls[1]["temperature"] == RETRY_TEMPERATURE
