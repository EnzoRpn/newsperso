"""Notifications push via ntfy (gratuit, auto-hébergeable).

Utilisé pour prévenir l'utilisateur sur son téléphone quand l'édition du
jour échoue ou quand une échéance économique majeure approche. Aucune
notification n'est envoyée si NTFY_URL n'est pas configurée : la fonction
est silencieuse et ne casse jamais le reste de l'application.
"""

from __future__ import annotations

import logging

import httpx

logger = logging.getLogger("newsperso.notifications")

NTFY_TIMEOUT = 10.0


async def send_ntfy(
    client: httpx.AsyncClient,
    url: str,
    message: str,
    title: str | None = None,
    priority: str | None = None,
    tags: str | None = None,
    token: str = "",
) -> bool:
    """Publie un message sur un topic ntfy ; renvoie True si publié."""
    if not url:
        return False
    headers: dict[str, str] = {}
    if title:
        headers["Title"] = title
    if priority:
        headers["Priority"] = priority
    if tags:
        headers["Tags"] = tags
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        response = await client.post(url, content=message, headers=headers)
        response.raise_for_status()
        return True
    except httpx.HTTPError as error:
        logger.warning("notification ntfy impossible : %s", error)
        return False
