"""Synthèse des dépêches par un LLM : Ollama (local) ou API Mistral."""

from __future__ import annotations

import json
import logging
import re

import httpx
from pydantic import BaseModel, Field, ValidationError

from .config import REGIONS, TOPICS

logger = logging.getLogger("newsperso.llm")

TIMEOUT = 300.0
TEMPERATURE = 0.3
REPEAT_PENALTY = 1.2
NUM_CTX = 12288
ARTICLE_NUM_PREDICT = 1200

# Options de repli anti-boucle : appliquées aux tentatives qui suivent un
# échec du modèle (« token repeat limit reached », JSON invalide, etc.).
RETRY_TEMPERATURE = 0.6
RETRY_REPEAT_PENALTY = 1.5

TOPICS_HINT = " ; ".join(TOPICS)
REGIONS_HINT = " ; ".join(REGIONS)

SYSTEM_PROMPT = (
    "Tu es rédacteur en chef d'une newsletter quotidienne française d'actualité "
    "internationale. Tu réponds UNIQUEMENT avec un objet JSON valide, sans texte autour."
)

USER_PROMPT_TEMPLATE = """Voici les dépêches brutes du jour, issues de plusieurs rédactions :

{depeches}{dedupe}

Consignes :
1. SÉlectionne jusqu'à {max_items} informations parmi les plus importantes et distinctes des dernières 24 heures ; vise AU MOINS 6 informations variées couvrant plusieurs zones géographiques différentes ; fusionne les doublons qui décrivent le même événement et garde la source la plus pertinente pour chacun.
2. Classe chaque information dans un des thèmes : {topics}.
3. Classe aussi chaque information dans une zone géographique : {regions} (utilise « Monde » pour un sujet global ou hors des zones listées).
4. Pour chaque information : un titre factuel en français, un résumé de 2 à 3 phrases (qui, quoi, où, pourquoi c'est important), le nom et l'URL EXACTE de la source fournie ci-dessus, sans jamais inventer d'URL.
5. "headline" : une phrase qui résume la journée. "essential" : exactement 3 points clés d'une ligne chacun.
6. "explain_title" et "explain_body" : un encadré pédagogique « Pour comprendre » : choisis un concept, un enjeu ou un contexte présent dans l'actualité du jour et explique-le en 4 à 6 phrases claires, accessibles à un lecteur non spécialiste.

Réponds en français, ton neutre et factuel, avec ce format JSON exact :
{{
  "headline": "...",
  "essential": ["...", "...", "..."],
  "items": [
    {{"topic": "...", "region": "...", "title": "...", "summary": "...", "source_name": "...", "source_url": "..."}}
  ],
  "explain_title": "...",
  "explain_body": "..."
}}"""


class DigestItem(BaseModel):
    topic: str = Field(description=f"Un des thèmes : {TOPICS_HINT}")
    region: str = Field(default="Monde", description=f"Une des zones : {REGIONS_HINT}")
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
    items: list[str],
    max_items: int,
    recent_headlines: list[str] | None = None,
    topics: tuple[str, ...] | None = None,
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
        topics=" ; ".join(topics or TOPICS),
        regions=REGIONS_HINT,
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
    client: httpx.AsyncClient,
    base_url: str,
    model: str,
    prompt: str,
    json_mode: bool = True,
    system: str = SYSTEM_PROMPT,
    num_predict: int | None = None,
    options_override: dict | None = None,
) -> str:
    options = {
        "temperature": TEMPERATURE,
        "repeat_penalty": REPEAT_PENALTY,
        "num_ctx": NUM_CTX,
        **(options_override or {}),
    }
    if num_predict is not None:
        options["num_predict"] = num_predict
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ],
        "stream": False,
        "options": options,
    }
    if json_mode:
        payload["format"] = "json"
    data = await _post_json(client, f"{base_url}/api/chat", payload)
    try:
        return data["message"]["content"]
    except (KeyError, TypeError) as error:
        raise LLMError(f"réponse Ollama inattendue : {error}") from error


async def _mistral_complete(
    client: httpx.AsyncClient,
    model: str,
    api_key: str,
    prompt: str,
    json_mode: bool = True,
    system: str = SYSTEM_PROMPT,
) -> str:
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ],
        "temperature": TEMPERATURE,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    data = await _post_json(
        client,
        "https://api.mistral.ai/v1/chat/completions",
        payload,
        headers={"Authorization": f"Bearer {api_key}"},
    )
    try:
        return data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as error:
        raise LLMError(f"réponse Mistral inattendue : {error}") from error


async def _complete(
    client: httpx.AsyncClient,
    prompt: str,
    json_mode: bool = True,
    system: str = SYSTEM_PROMPT,
    num_predict: int | None = None,
    options_override: dict | None = None,
    **kwargs: str,
) -> str:
    if kwargs["provider"] == "mistral":
        if not kwargs["mistral_api_key"]:
            raise LLMAuthError("MISTRAL_API_KEY manquante pour le fournisseur mistral")
        return await _mistral_complete(
            client,
            kwargs["mistral_model"],
            kwargs["mistral_api_key"],
            prompt,
            json_mode=json_mode,
            system=system,
        )
    return await _ollama_complete(
        client,
        kwargs["ollama_url"],
        kwargs["ollama_model"],
        prompt,
        json_mode=json_mode,
        system=system,
        num_predict=num_predict,
        options_override=options_override,
    )


async def _summarize_once(
    client: httpx.AsyncClient, prompt: str, settings: dict
) -> Digest:
    """Un passage complet : appel LLM (retry si erreur) puis parsing (retry si JSON invalide)."""
    try:
        raw = await _complete(client, prompt, **settings)
    except LLMError as error:
        logger.warning(
            "échec LLM (%s), nouvelle tentative avec options renforcées", error
        )
        raw = await _complete(
            client, prompt, options_override=RETRY_OPTIONS, **settings
        )
    try:
        return parse_digest(raw)
    except (json.JSONDecodeError, ValidationError) as error:
        logger.warning("sortie LLM invalide, nouvelle tentative : %s", error)
        retry_prompt = (
            prompt
            + "\n\nIMPORTANT : ta réponse précédente n'était pas un JSON valide. "
            "Réponds cette fois UNIQUEMENT avec l'objet JSON demandé, rien d'autre."
        )
        raw = await _complete(
            client, retry_prompt, options_override=RETRY_OPTIONS, **settings
        )
        try:
            return parse_digest(raw)
        except (json.JSONDecodeError, ValidationError) as error:
            raise LLMError(
                f"sortie LLM invalide après nouvelle tentative : {error}"
            ) from error


RETRY_OPTIONS = {
    "temperature": RETRY_TEMPERATURE,
    "repeat_penalty": RETRY_REPEAT_PENALTY,
}

MIN_ITEMS_TARGET = 6

NUDGE_NOTE = (
    "\n\nIMPORTANT : ta sélection est trop courte. Produis AU MOINS "
    f"{MIN_ITEMS_TARGET} informations variées, issues de zones géographiques "
    "différentes, en respectant le format JSON demandé."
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
    topics: tuple[str, ...] | None = None,
) -> Digest:
    settings = {
        "provider": provider,
        "ollama_url": ollama_url,
        "ollama_model": ollama_model,
        "mistral_api_key": mistral_api_key,
        "mistral_model": mistral_model,
    }
    prompt = build_prompt(prompt_lines, max_items, recent_headlines, topics)
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        digest = await _summarize_once(client, prompt, settings)
        if len(digest.items) < min(4, max_items):
            logger.warning(
                "sélection trop courte (%d information(s)), relance avec consigne renforcée",
                len(digest.items),
            )
            try:
                nudged = await _summarize_once(client, prompt + NUDGE_NOTE, settings)
            except LLMError as error:
                logger.warning(
                    "relance impossible (%s), première sélection conservée", error
                )
                return digest
            if len(nudged.items) > len(digest.items):
                digest = nudged
    return digest


ARTICLE_SYSTEM_PROMPT = (
    "Tu es journaliste francophone. Tu réponds en texte simple, jamais en JSON."
)

ARTICLE_PROMPT_TEMPLATE = """
À partir des seules informations ci-dessous, rédige un article journalistique rigoureux en français sur le sujet : « {title} ».

Information parue dans la newsletter : {summary}
Source : {source_name} — {source_url}

Éléments disponibles (dépêche d'origine) :
{context}

Structure attendue — quatre sections dans cet ordre, chacune ouverte par son intitulé suivi de deux-points, en début de paragraphe :
1. « Les faits : » uniquement ce qui est établi par les éléments fournis (qui, quoi, où, quand, chiffres exacts s'ils sont donnés).
2. « Le contexte : » rappel factuel utile et définitions des notions techniques, expliquées avec précision pour un lecteur non spécialiste mais exigeant.
3. « Les enjeux : » conséquences économiques, diplomatiques ou sociales possibles, formulées avec prudence (« pourrait », « selon les éléments disponibles »).
4. « Ce qu'il faut surveiller : » échéances ou signaux concrets à suivre, uniquement s'ils se déduisent des éléments fournis.

Consignes :
- ton neutre, précis, style factuel proche de l'analyse ;
- n'invente AUCUN fait, chiffre, citation ou nom absent des éléments fournis ; si une information manque, signale-le explicitement au lieu de spéculer ;
- toute projection reste clairement conditionnelle ;
- réponds uniquement avec le texte de l'article, sans titre ni formule de conclusion générique.
"""


async def develop_article(
    title: str,
    summary: str,
    source_name: str,
    source_url: str,
    context: str,
    provider: str,
    ollama_url: str = "http://localhost:11434",
    ollama_model: str = "mistral",
    mistral_api_key: str = "",
    mistral_model: str = "mistral-medium-latest",
) -> str:
    """Rédige un article détaillé sur une information, en texte simple."""
    prompt = ARTICLE_PROMPT_TEMPLATE.format(
        title=title,
        summary=summary,
        source_name=source_name or "non renseignée",
        source_url=source_url or "non renseignée",
        context=context or summary,
    )
    settings = {
        "provider": provider,
        "ollama_url": ollama_url,
        "ollama_model": ollama_model,
        "mistral_api_key": mistral_api_key,
        "mistral_model": mistral_model,
    }
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        try:
            article = await _complete(
                client,
                prompt,
                json_mode=False,
                system=ARTICLE_SYSTEM_PROMPT,
                num_predict=ARTICLE_NUM_PREDICT,
                **settings,  # type: ignore[arg-type]  # clés provider/model uniquement
            )
        except LLMError as error:
            logger.warning(
                "échec de rédaction (%s), nouvelle tentative avec options renforcées",
                error,
            )
            article = await _complete(
                client,
                prompt,
                json_mode=False,
                system=ARTICLE_SYSTEM_PROMPT,
                num_predict=ARTICLE_NUM_PREDICT,
                options_override=RETRY_OPTIONS,
                **settings,
            )
    return article.strip()
