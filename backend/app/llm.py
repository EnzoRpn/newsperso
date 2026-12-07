"""Synthèse des dépêches par un LLM : Ollama (local) ou API Mistral."""

from __future__ import annotations

import json
import logging
import re

import httpx
from pydantic import BaseModel, Field, ValidationError

from .config import TOPICS

logger = logging.getLogger("newsperso.llm")

TIMEOUT = 300.0
TEMPERATURE = 0.2

TOPICS_HINT = " ; ".join(TOPICS)

SYSTEM_PROMPT = (
    "Tu es rédacteur en chef d'une newsletter quotidienne française d'actualité "
    "internationale. Tu réponds UNIQUEMENT avec un objet JSON valide, sans texte autour."
)

USER_PROMPT_TEMPLATE = """Voici les dépêches brutes du jour, issues de plusieurs rédactions :

{depeches}{dedupe}

Consignes :
1. Sélectionne les {max_items} informations les plus importantes et distinctes des dernières 24 heures ; fusionne les doublons qui décrivent le même événement et garde la source la plus pertinente pour chacun.
2. Classe chaque information dans un des thèmes : {topics}.
3. Pour chaque information : un titre factuel en français, un résumé de 2 à 3 phrases (qui, quoi, où, pourquoi c'est important), le nom et l'URL EXACTE de la source fournie ci-dessus, sans jamais inventer d'URL.
4. "headline" : une phrase qui résume la journée. "essential" : exactement 3 points clés d'une ligne chacun.
5. "explain_title" et "explain_body" : un encadré pédagogique « Pour comprendre » : choisis un concept, un enjeu ou un contexte présent dans l'actualité du jour et explique-le en 4 à 6 phrases claires, accessibles à un lecteur non spécialiste.

Réponds en français, ton neutre et factuel, avec ce format JSON exact :
{{
  "headline": "...",
  "essential": ["...", "...", "..."],
  "items": [
    {{"topic": "...", "title": "...", "summary": "...", "source_name": "...", "source_url": "..."}}
  ],
  "explain_title": "...",
  "explain_body": "..."
}}"""


class DigestItem(BaseModel):
    topic: str = Field(description=f"Un des thèmes : {TOPICS_HINT}")
    title: str
    summary: str
    source_name: str = ""
    source_url: str = ""


class Digest(BaseModel):
    headline: str
    essential: list[str] = Field(min_length=1, max_length=5)
    items: list[DigestItem] = Field(min_length=1)
    explain_title: str
    explain_body: str


class LLMAuthError(RuntimeError):
    pass


class LLMError(RuntimeError):
    pass


def extract_json(raw: str) -> dict:
    text = raw.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.DOTALL)
    if fence:
        text = fence.group(1)
    else:
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end > start:
            text = text[start : end + 1]
    return json.loads(text)


def parse_digest(raw: str) -> Digest:
    return Digest.model_validate(extract_json(raw))


def build_prompt(
    items: list[str], max_items: int, recent_headlines: list[str] | None = None
) -> str:
    dedupe_block = ""
    if recent_headlines:
        headlines = "\n".join(f"- {title}" for title in recent_headlines)
        dedupe_block = (
            "\n\nInformations déjà parues dans les éditions précédentes "
            f"(ne les reprends PAS, sauf évolution majeure survenue ces dernières "
            "24 heures — dans ce cas, mets en avant uniquement ce qui a changé) :\n"
            f"{headlines}"
        )
    return USER_PROMPT_TEMPLATE.format(
        depeches="\n".join(items),
        max_items=max_items,
        topics=TOPICS_HINT,
        dedupe=dedupe_block,
    )


async def _post_json(
    client: httpx.AsyncClient, url: str, payload: dict, headers: dict | None = None
) -> dict:
    response = await client.post(url, json=payload, headers=headers or {})
    if response.status_code in (401, 403):
        raise LLMAuthError(f"refus du fournisseur LLM ({response.status_code})")
    try:
        response.raise_for_status()
    except httpx.HTTPStatusError as error:
        detail = response.text.strip()[:200]
        raise LLMError(
            f"erreur {response.status_code} du fournisseur LLM : {detail or 'sans détail'}"
        ) from error
    return response.json()


async def _ollama_complete(
    client: httpx.AsyncClient, base_url: str, model: str, prompt: str
) -> str:
    data = await _post_json(
        client,
        f"{base_url}/api/chat",
        {
            "model": model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            "stream": False,
            "format": "json",
            "options": {"temperature": TEMPERATURE},
        },
    )
    try:
        return data["message"]["content"]
    except (KeyError, TypeError) as error:
        raise LLMError(f"réponse Ollama inattendue : {error}") from error


async def _mistral_complete(
    client: httpx.AsyncClient, model: str, api_key: str, prompt: str
) -> str:
    data = await _post_json(
        client,
        "https://api.mistral.ai/v1/chat/completions",
        {
            "model": model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            "temperature": TEMPERATURE,
            "response_format": {"type": "json_object"},
        },
        headers={"Authorization": f"Bearer {api_key}"},
    )
    try:
        return data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as error:
        raise LLMError(f"réponse Mistral inattendue : {error}") from error


async def _complete(client: httpx.AsyncClient, prompt: str, **kwargs: str) -> str:
    if kwargs["provider"] == "mistral":
        if not kwargs["mistral_api_key"]:
            raise LLMAuthError("MISTRAL_API_KEY manquante pour le fournisseur mistral")
        return await _mistral_complete(
            client, kwargs["mistral_model"], kwargs["mistral_api_key"], prompt
        )
    return await _ollama_complete(
        client, kwargs["ollama_url"], kwargs["ollama_model"], prompt
    )


async def summarize(
    prompt_lines: list[str],
    max_items: int,
    provider: str,
    ollama_url: str = "http://localhost:11434",
    ollama_model: str = "mistral",
    mistral_api_key: str = "",
    mistral_model: str = "mistral-medium-latest",
    recent_headlines: list[str] | None = None,
) -> Digest:
    settings = {
        "provider": provider,
        "ollama_url": ollama_url,
        "ollama_model": ollama_model,
        "mistral_api_key": mistral_api_key,
        "mistral_model": mistral_model,
    }
    prompt = build_prompt(prompt_lines, max_items, recent_headlines)
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        raw = await _complete(client, prompt, **settings)
    try:
        return parse_digest(raw)
    except (json.JSONDecodeError, ValidationError) as error:
        logger.warning("sortie LLM invalide, nouvelle tentative : %s", error)
        retry_prompt = (
            prompt
            + "\n\nIMPORTANT : ta réponse précédente n'était pas un JSON valide. "
            "Réponds cette fois UNIQUEMENT avec l'objet JSON demandé, rien d'autre."
        )
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            raw = await _complete(client, retry_prompt, **settings)
        try:
            return parse_digest(raw)
        except (json.JSONDecodeError, ValidationError) as error:
            raise LLMError(
                f"sortie LLM invalide après nouvelle tentative : {error}"
            ) from error
