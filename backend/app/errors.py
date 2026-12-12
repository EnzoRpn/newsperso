"""Codification courte des erreurs pour transmission et diagnostic facile.

Chaque erreur enregistrée reçoit un code compact (ex. ``HTTP-502``,
``LLM-ERR``, ``NET-TIMEOUT``) que l'utilisateur peut recopier tel quel
dans un bug report.
"""

from __future__ import annotations

import asyncio
import sqlite3

import httpx

from .llm import LLMAuthError, LLMError

ERROR_UNKNOWN = "UNKNOWN"


def describe_error(error: BaseException) -> str:
    """Renvoie un code court et stable décrivant le type d'erreur."""
    if isinstance(error, httpx.HTTPStatusError):
        return f"HTTP-{error.response.status_code}"
    if isinstance(error, (httpx.ConnectError, httpx.ConnectTimeout)):
        return "NET-UNREACH"
    if isinstance(error, httpx.TimeoutException):
        return "NET-TIMEOUT"
    if isinstance(error, (httpx.HTTPError, httpx.InvalidURL)):
        return "NET-ERR"
    if isinstance(error, LLMAuthError):
        return "LLM-AUTH"
    if isinstance(error, LLMError):
        return "LLM-ERR"
    if isinstance(error, asyncio.TimeoutError):
        return "NET-TIMEOUT"
    if isinstance(error, sqlite3.Error):
        return "DB-ERR"
    if isinstance(error, RuntimeError):
        return "RUNTIME"
    if isinstance(error, ValueError):
        return "VALUE"
    if isinstance(error, KeyError):
        return "DATA-KEY"
    if isinstance(error, (TypeError, IndexError)):
        return "DATA-SHAPE"
    return type(error).__name__.upper()[:24] or ERROR_UNKNOWN
