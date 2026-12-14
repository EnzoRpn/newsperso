"""API FastAPI de newsperso : sert l'interface web et l'API JSON."""

from __future__ import annotations

# Marqueur de build : affiché dans l'UI et renvoyé par /api/status.
# Sert à vérifier à distance que le conteneur tourne bien sur la dernière image
# (docker compose up -d sans --build garde l'ancienne image !).
APP_VERSION = "2.2.0"

import asyncio
import hashlib
import hmac
import html
import io
import logging
import sqlite3
import time
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import qrcode
import qrcode.image.svg
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from .config import load_config
from .database import (
    delete_old_editions,
    get_calendar,
    get_edition,
    get_item,
    get_tape,
    init_db,
    latest_edition_date,
    list_editions,
    recent_errors,
    record_error,
    save_calendar,
    save_tape,
    search_editions,
    today_key,
    update_item_article,
)
from .errors import describe_error, error_text
from .events import CALENDAR_TIMEOUT, fetch_calendar
from .llm import develop_article
from .market import MARKET_TIMEOUT, USER_AGENT, fetch_indicators
from .newsletter import generate_edition
from .notifications import NTFY_TIMEOUT, send_ntfy
from .printview import render_print_html
from .tape import TAPE_INTERVAL_MINUTES, fetch_tape
from .tts import TTSError, TTSUnavailable, synthesize_briefing

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s"
)
logger = logging.getLogger("newsperso.api")

STATIC_DIR = Path(__file__).parent / "static"

config = load_config()
generation_lock = asyncio.Lock()
status: dict = {
    "generating": False,
    "last_error": None,
    "last_generation": None,
    "next_run": None,
}


async def _notify(title: str, message: str, priority: str = "high") -> bool:
    """Notification ntfy (no-op si NTFY_URL n'est pas configurée)."""
    if not config.ntfy_url:
        return False
    async with httpx.AsyncClient(timeout=NTFY_TIMEOUT) as client:
        return await send_ntfy(
            client,
            config.ntfy_url,
            message,
            title=title,
            priority=priority,
            token=config.ntfy_token,
        )


_sent_alerts: set[str] = set()


async def _check_calendar_alerts() -> None:
    """Prévient via ntfy quand une échéance High approche (toutes les 5 min)."""
    if not config.ntfy_url:
        return
    try:
        events = get_calendar(config.db_path, limit=200)
    except sqlite3.Error as error:
        logger.warning("calendrier illisible pour les alertes : %s", error)
        return
    zone = ZoneInfo(config.timezone)
    now = datetime.now(zone)
    window = timedelta(minutes=config.ntfy_event_minutes)
    for event in events:
        if (event.get("impact") or "").lower() != "high":
            continue
        raw = event.get("datetime_iso") or ""
        try:
            when = datetime.fromisoformat(raw)
        except ValueError:
            continue
        if not now <= when <= now + window:
            continue
        if raw in _sent_alerts:
            continue
        _sent_alerts.add(raw)
        if len(_sent_alerts) > 500:
            _sent_alerts.clear()
        local = when.astimezone(zone)
        await _notify(
            "newsperso : échéance majeure imminente",
            f"{event.get('title', 'événement')} ({event.get('country', '')}) "
            f"à {local:%H:%M} — impact élevé.",
        )


async def _run_generation() -> dict:
    if generation_lock.locked():
        raise HTTPException(status_code=409, detail="Une génération est déjà en cours")
    async with generation_lock:
        status["generating"] = True
        status["last_error"] = None
        try:
            edition = await generate_edition(config)
            status["last_generation"] = datetime.now(
                ZoneInfo(config.timezone)
            ).isoformat(timespec="seconds")
            return edition
        except (RuntimeError, httpx.HTTPError) as error:
            text = error_text(error)
            status["last_error"] = text
            logger.error("échec de génération : %s", text)
            try:
                record_error(
                    config.db_path,
                    text,
                    config.timezone,
                    code=describe_error(error),
                )
            except sqlite3.Error:
                pass
            try:
                await _notify(
                    "newsperso : échec de génération",
                    f"L'édition du jour n'a pas pu être générée : {text}. "
                    "Le mode secours sans IA prendra le relais si activé.",
                )
            except httpx.HTTPError:
                pass
            raise HTTPException(status_code=502, detail=text) from error
        finally:
            status["generating"] = False


async def _scheduled_generation() -> None:
    try:
        await _run_generation()
    except HTTPException:
        pass
    except Exception as error:  # noqa: BLE001 - garde-fou tâche détachée
        logger.error("génération en arrière-plan échouée : %s", error_text(error))


STARTUP_GENERATION_ATTEMPTS = 3
STARTUP_GENERATION_DELAY = 30.0


async def _maybe_generate_on_startup() -> None:
    if not config.generate_on_startup:
        return
    if latest_edition_date(config.db_path) == today_key(config.timezone):
        return
    logger.info("aucune édition aujourd'hui : génération au démarrage")
    for attempt in range(1, STARTUP_GENERATION_ATTEMPTS + 1):
        try:
            await _run_generation()
            return
        except HTTPException:
            if attempt >= STARTUP_GENERATION_ATTEMPTS:
                logger.error(
                    "génération au démarrage abandonnée après %s essais", attempt
                )
                return
            logger.info(
                "génération au démarrage réessayée dans %s s (essai %s/%s)",
                STARTUP_GENERATION_DELAY,
                attempt,
                STARTUP_GENERATION_ATTEMPTS,
            )
            await asyncio.sleep(STARTUP_GENERATION_DELAY)


def _scheduled_retention() -> None:
    """Purge quotidienne des éditions au-delà de RETENTION_DAYS (0 = off)."""
    if config.retention_days <= 0:
        return
    try:
        deleted = delete_old_editions(
            config.db_path, config.retention_days, config.timezone
        )
    except sqlite3.Error as error:
        logger.warning("purge des éditions impossible : %s", error)
        return
    if deleted:
        logger.info(
            "rétention : %s édition(s) supprimée(s) (> %s jours)",
            deleted,
            config.retention_days,
        )


async def _refresh_tape() -> int:
    """Met à jour le ruban d'informations et le calendrier économique."""
    items = await fetch_tape(list(config.feeds))
    total = save_tape(config.db_path, items)
    try:
        async with httpx.AsyncClient(
            timeout=CALENDAR_TIMEOUT,
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT},
        ) as client:
            events = await fetch_calendar(client)
        save_calendar(config.db_path, events)
        logger.info("calendrier actualisé : %s échéance(s)", len(events))
    except (RuntimeError, httpx.HTTPError, ValueError) as error:
        logger.warning("calendrier économique indisponible : %s", error)
    logger.info("ruban actualisé : %s titre(s) en base", total)
    return total


async def _maybe_refresh_tape_on_startup() -> None:
    if not config.tape_on_startup:
        return
    try:
        await _refresh_tape()
    except (RuntimeError, httpx.HTTPError) as error:
        logger.warning("ruban indisponible au démarrage : %s", error)


def _next_run_iso() -> str | None:
    scheduler = getattr(app.state, "scheduler", None)
    if scheduler is None:
        return None
    jobs = [job for job in scheduler.get_jobs() if job.id == "daily_newsletter"]
    if not jobs:
        return None
    next_run = jobs[0].next_run_time
    return next_run.isoformat() if next_run else None


@asynccontextmanager
async def lifespan(application: FastAPI):
    init_db(config.db_path)
    from apscheduler.schedulers.asyncio import AsyncIOScheduler
    from apscheduler.triggers.cron import CronTrigger
    from apscheduler.triggers.interval import IntervalTrigger

    scheduler = AsyncIOScheduler(timezone=config.timezone)
    scheduler.add_job(
        _scheduled_generation,
        CronTrigger(hour=config.hour, minute=config.minute, timezone=config.timezone),
        id="daily_newsletter",
        misfire_grace_time=3600,
        coalesce=True,
    )
    scheduler.add_job(
        _refresh_tape,
        IntervalTrigger(minutes=TAPE_INTERVAL_MINUTES),
        id="news_tape",
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        _check_calendar_alerts,
        IntervalTrigger(minutes=5),
        id="ntfy_alerts",
        max_instances=1,
        coalesce=True,
    )
    if config.retention_days > 0:
        scheduler.add_job(
            _scheduled_retention,
            CronTrigger(hour=4, minute=30, timezone=config.timezone),
            id="retention",
            misfire_grace_time=3600,
            coalesce=True,
        )
    scheduler.start()
    application.state.scheduler = scheduler
    startup_task = asyncio.create_task(_maybe_generate_on_startup())
    tape_task = asyncio.create_task(_maybe_refresh_tape_on_startup())
    try:
        yield
    finally:
        for task in (startup_task, tape_task):
            task.cancel()
            # attend l'arrêt effectif pour éviter tout « Task was destroyed »
            with suppress(asyncio.CancelledError, Exception):
                await task
        scheduler.shutdown(wait=False)


app = FastAPI(title="newsperso", lifespan=lifespan)


LLM_CHECK_INTERVAL = 30.0
_llm_cache: dict = {
    "checked_at": 0.0,
    "value": {"reachable": True, "model_ready": True, "detail": ""},
}


async def _check_llm() -> dict:
    """Disponibilité du fournisseur LLM, réévaluée au plus toutes les 30 s."""
    now = time.monotonic()
    if now - _llm_cache["checked_at"] < LLM_CHECK_INTERVAL:
        return _llm_cache["value"]
    if config.provider == "ollama":
        try:
            async with httpx.AsyncClient(timeout=2.5) as client:
                response = await client.get(f"{config.ollama_url}/api/tags")
                response.raise_for_status()
                names = [
                    str(model.get("name", ""))
                    for model in response.json().get("models", [])
                ]
                model_ready = any(
                    name == config.ollama_model
                    or name.split(":", 1)[0] == config.ollama_model
                    for name in names
                )
                value = {
                    "reachable": True,
                    "model_ready": model_ready,
                    "detail": ""
                    if model_ready
                    else f"modèle « {config.ollama_model} » absent d'Ollama "
                    f"(ollama pull {config.ollama_model})",
                }
        except (httpx.HTTPError, ValueError):
            value = {
                "reachable": False,
                "model_ready": False,
                "detail": f"Ollama injoignable ({config.ollama_url})",
            }
    else:
        ready = bool(config.mistral_api_key)
        value = {
            "reachable": ready,
            "model_ready": ready,
            "detail": "" if ready else "MISTRAL_API_KEY non configurée",
        }
    _llm_cache.update(checked_at=now, value=value)
    return value


@app.get("/api/status")
async def api_status() -> dict:
    status["next_run"] = _next_run_iso()
    return {
        "version": APP_VERSION,
        "tts": {
            "configured": bool(config.piper_voice),
            "voice": config.piper_voice.rsplit("/", 1)[-1]
            if config.piper_voice
            else "",
        },
        "provider": config.provider,
        "model": config.mistral_model
        if config.provider == "mistral"
        else config.ollama_model,
        "schedule": f"{config.hour:02d}:{config.minute:02d} ({config.timezone})",
        "feeds": [{"url": url, "name": name} for url, name in config.feeds],
        "llm": await _check_llm(),
        **status,
    }


@app.get("/api/search")
async def api_search(q: str) -> list[dict]:
    return search_editions(config.db_path, q)


@app.get("/api/errors")
async def api_errors() -> list[dict]:
    return recent_errors(config.db_path)


@app.get("/api/tape")
async def api_tape(limit: int = 100) -> list[dict]:
    """Ruban d'informations en continu (flux RSS, sans synthèse LLM)."""
    return get_tape(config.db_path, limit=limit)


@app.get("/api/calendar")
async def api_calendar(limit: int = 40) -> list[dict]:
    """Échéances économiques à venir (calendrier hebdomadaire public)."""
    cutoff = datetime.now(UTC).isoformat(timespec="seconds")
    return get_calendar(config.db_path, limit=limit, after=cutoff)


@app.get("/api/indicators")
async def api_indicators() -> list[dict]:
    """Indicateurs de marché relevés en direct (changes BCE, indices, matières)."""
    async with httpx.AsyncClient(
        timeout=MARKET_TIMEOUT, headers={"User-Agent": USER_AGENT}
    ) as client:
        return await fetch_indicators(client)


@app.post("/api/items/{item_id}/article")
async def api_item_article(item_id: int) -> dict:
    item = get_item(config.db_path, item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Information introuvable")
    if item["article"]:
        return {"id": item_id, "article": item["article"]}
    try:
        article = await develop_article(
            item["title"],
            item["summary"],
            item["source_name"],
            item["source_url"],
            item["source_summary"] or item["summary"],
            provider=config.provider,
            ollama_url=config.ollama_url,
            ollama_model=config.ollama_model,
            mistral_api_key=config.mistral_api_key,
            mistral_model=config.mistral_model,
        )
    except (RuntimeError, httpx.HTTPError) as error:
        text = error_text(error)
        status["last_error"] = text
        logger.error("échec de rédaction détaillée : %s", text)
        try:
            record_error(
                config.db_path,
                f"Article détaillé : {text}",
                config.timezone,
                code=describe_error(error),
            )
        except sqlite3.Error:
            pass
        raise HTTPException(status_code=502, detail=text) from error
    update_item_article(config.db_path, item_id, article)
    return {"id": item_id, "article": article}


@app.get("/api/qr")
def api_qr(data: str = "") -> Response:
    """QR code SVG généré 100 % localement (aucun service externe)."""
    if not data.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="URL invalide")
    if len(data) > 512:
        raise HTTPException(status_code=400, detail="URL trop longue")
    image = qrcode.make(
        data, image_factory=qrcode.image.svg.SvgPathImage, box_size=8, border=2
    )
    buffer = io.BytesIO()
    image.save(buffer)
    return Response(content=buffer.getvalue(), media_type="image/svg+xml")


@app.get("/api/editions")
async def api_editions() -> list[dict]:
    return list_editions(config.db_path)


@app.get("/api/editions/{edition_id}")
async def api_edition(edition_id: int) -> dict:
    edition = get_edition(config.db_path, edition_id)
    if edition is None:
        raise HTTPException(status_code=404, detail="Édition introuvable")
    return edition


@app.get("/api/editions/{edition_id}/print")
def api_print(edition_id: int) -> Response:
    """Vue imprimable de l'édition : PDF via la boîte d'impression du navigateur."""
    edition = get_edition(config.db_path, edition_id)
    if edition is None:
        raise HTTPException(status_code=404, detail="Édition introuvable")
    return Response(
        content=render_print_html(edition),
        media_type="text/html; charset=utf-8",
    )


@app.get("/api/editions/{edition_id}/tts")
def api_tts(edition_id: int) -> Response:
    """Briefing vocal de l'édition en WAV (Piper, 100 % local, mis en cache)."""
    if not config.piper_voice:
        raise HTTPException(
            status_code=503,
            detail="Synthèse Piper non configurée (voir PIPER_VOICE dans le tutoriel)",
        )
    edition = get_edition(config.db_path, edition_id)
    if edition is None:
        raise HTTPException(status_code=404, detail="Édition introuvable")
    try:
        wav = synthesize_briefing(edition, config.piper_voice, config.data_dir)
    except TTSUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except TTSError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return Response(
        content=wav,
        media_type="audio/wav",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@app.get("/api/editions/{edition_id}/export.md")
async def api_export(edition_id: int) -> PlainTextResponse:
    edition = get_edition(config.db_path, edition_id)
    if edition is None:
        raise HTTPException(status_code=404, detail="Édition introuvable")
    return PlainTextResponse(
        edition["markdown"],
        media_type="text/markdown",
        headers={
            "Content-Disposition": (
                f'attachment; filename="newsletter-monde-{edition["edition_date"]}.md"'
            )
        },
    )


# Tâches d'arrière-plan : asyncio ne conserve qu'une référence faible aux
# tâches ; sans ce registre, une génération lancée par POST /api/generate
# pourrait être ramassée par le GC en pleine exécution.
_background_tasks: set[asyncio.Task] = set()


@app.post("/api/generate")
async def api_generate() -> dict:
    if generation_lock.locked():
        raise HTTPException(status_code=409, detail="Une génération est déjà en cours")
    task = asyncio.create_task(_scheduled_generation())
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    return {"started": True}


# ══════════ Flux RSS de sortie : lire les éditions dans un lecteur externe ══════════


@app.get("/feed.xml")
def api_feed(request: Request) -> Response:
    """Flux RSS des dernières éditions (FreshRSS, Thunderbird, netvibes…)."""
    editions = list_editions(config.db_path)[:10]
    base = str(request.base_url).rstrip("/")
    items: list[str] = []
    for edition in editions:
        title = f"Newsletter Monde — {edition['edition_date']}"
        link = f"{base}/api/editions/{edition['id']}"
        description = html.escape(
            f"{edition['headline']}",
        )
        items.append(
            "<item>"
            f"<title>{html.escape(title)}</title>"
            f"<link>{html.escape(link)}</link>"
            f"<guid>{html.escape(link)}</guid>"
            f"<pubDate>{_rss_date(edition['edition_date'])}</pubDate>"
            f"<description>{description}</description>"
            "</item>"
        )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<rss version="2.0"><channel>'
        f"<title>{html.escape('newsperso — Newsletter Monde')}</title>"
        f"<link>{html.escape(base)}</link>"
        "<description>Votre briefing quotidien sur le monde, 100 % local.</description>"
        "<language>fr</language>" + "".join(items) + "</channel></rss>"
    )
    return Response(content=xml, media_type="application/rss+xml; charset=utf-8")


def _rss_date(edition_date: str) -> str:
    """Date RFC 822 pour le RSS (12:00 UTC, l'heure exacte importe peu)."""
    try:
        moment = datetime.strptime(edition_date, "%Y-%m-%d").replace(tzinfo=UTC)
    except ValueError:
        moment = datetime.now(UTC)
    return moment.strftime("%a, %d %b %Y 12:00:00 +0000")


# ══════════ Accès protégé : APP_PASSWORD (optionnel, pour exposition hors LAN) ══════════

AUTH_COOKIE = "newsperso_auth"


def _auth_token() -> str:
    """Jeton de session dérivé du mot de passe (aucun stockage côté serveur)."""
    return hashlib.sha256(f"newsperso:{config.password}".encode()).hexdigest()[:32]


def _is_authed(request: Request) -> bool:
    return hmac.compare_digest(request.cookies.get(AUTH_COOKIE, ""), _auth_token())


_LOGIN_PAGE = """<!DOCTYPE html>
<html lang="fr"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>newsperso — connexion</title><style>
  * {{ box-sizing: border-box; }}
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
         background: #070b13; color: #eef2f9; display: flex; align-items: center;
         justify-content: center; min-height: 100vh; margin: 0; }}
  .box {{ background: #0d1421; border: 1px solid #1f2c44; border-radius: 16px;
         padding: 2.2rem 2.4rem; width: min(380px, 92vw); }}
  h1 {{ margin: 0 0 0.3rem; font-size: 1.4rem; }}
  p {{ margin: 0 0 1.4rem; color: #9fb0c8; font-size: 0.85rem; }}
  input {{ width: 100%; padding: 0.65rem 0.8rem; border-radius: 10px;
          border: 1px solid #1f2c44; background: #121b2c; color: #eef2f9;
          font-size: 1rem; }}
  button {{ width: 100%; margin-top: 0.9rem; padding: 0.7rem; border: none;
           border-radius: 10px; background: linear-gradient(135deg, #f2bc55, #d99a2b);
           color: #10131a; font-weight: 700; font-size: 1rem; cursor: pointer; }}
  .err {{ color: #f0654a; font-size: 0.85rem; margin-top: 0.8rem; }}
</style></head><body>
  <form class="box" method="post" action="/login">
    <h1>📰 newsperso</h1>
    <p>Cette instance est protégée — saisissez le mot de passe (APP_PASSWORD).</p>
    <input type="password" name="password" placeholder="Mot de passe" autofocus required>
    <button type="submit">Entrer</button>
    {error}
  </form>
</body></html>"""


@app.get("/login")
async def login_page() -> Response:
    return Response(
        content=_LOGIN_PAGE.format(error=""), media_type="text/html; charset=utf-8"
    )


@app.post("/login")
async def login_submit(request: Request) -> Response:
    form = await request.form()
    password = str(form.get("password", ""))
    if hmac.compare_digest(password, config.password):
        response = RedirectResponse("/", status_code=303)
        response.set_cookie(
            AUTH_COOKIE,
            _auth_token(),
            max_age=60 * 60 * 24 * 30,
            httponly=True,
            samesite="lax",
        )
        return response
    return Response(
        content=_LOGIN_PAGE.format(
            error='<p class="err">Mot de passe incorrect — réessayez.</p>'
        ),
        media_type="text/html; charset=utf-8",
        status_code=401,
    )


@app.middleware("http")
async def _auth_gate(request: Request, call_next):
    """Si APP_PASSWORD est défini, tout ce qui porte des données exige la session."""
    if not config.password:
        return await call_next(request)
    path = request.url.path
    # la page de connexion et les assets sans donnée restent ouverts
    if path in ("/login", "/style.css", "/app.js", "/favicon.ico"):
        return await call_next(request)
    if _is_authed(request):
        return await call_next(request)
    if path.startswith("/api/") or path == "/feed.xml":
        return JSONResponse(
            status_code=401, content={"detail": "Authentification requise"}
        )
    return RedirectResponse("/login", status_code=303)


# le montage statique vient en dernier : il n'intercepte pas /feed.xml ni /login
app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
