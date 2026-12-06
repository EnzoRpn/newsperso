"""API FastAPI de newsperso : sert l'interface web et l'API JSON."""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import FastAPI, HTTPException
from fastapi.responses import PlainTextResponse
from fastapi.staticfiles import StaticFiles

from .config import load_config
from .database import (
    get_edition,
    init_db,
    latest_edition_date,
    list_editions,
    today_key,
)
from .llm import LLMAuthError, LLMError
from .newsletter import generate_edition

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
        except (RuntimeError, LLMAuthError, LLMError) as error:
            status["last_error"] = str(error)
            logger.error("échec de génération : %s", error)
            raise HTTPException(status_code=502, detail=str(error)) from error
        finally:
            status["generating"] = False


async def _scheduled_generation() -> None:
    try:
        await _run_generation()
    except HTTPException:
        pass


async def _maybe_generate_on_startup() -> None:
    if not config.generate_on_startup:
        return
    if latest_edition_date(config.db_path) == today_key(config.timezone):
        return
    logger.info("aucune édition aujourd'hui : génération au démarrage")
    try:
        await _run_generation()
    except HTTPException:
        pass


def _next_run_iso() -> str | None:
    scheduler = getattr(app.state, "scheduler", None)
    if scheduler is None:
        return None
    jobs = scheduler.get_jobs()
    if not jobs:
        return None
    next_run = jobs[0].next_run_time
    return next_run.isoformat() if next_run else None


@asynccontextmanager
async def lifespan(application: FastAPI):
    init_db(config.db_path)
    from apscheduler.schedulers.asyncio import AsyncIOScheduler
    from apscheduler.triggers.cron import CronTrigger

    scheduler = AsyncIOScheduler(timezone=config.timezone)
    scheduler.add_job(
        _scheduled_generation,
        CronTrigger(hour=config.hour, minute=config.minute, timezone=config.timezone),
        id="daily_newsletter",
        misfire_grace_time=3600,
        coalesce=True,
    )
    scheduler.start()
    application.state.scheduler = scheduler
    startup_task = asyncio.create_task(_maybe_generate_on_startup())
    try:
        yield
    finally:
        startup_task.cancel()
        scheduler.shutdown(wait=False)


app = FastAPI(title="newsperso", lifespan=lifespan)


@app.get("/api/status")
async def api_status() -> dict:
    status["next_run"] = _next_run_iso()
    return {
        "provider": config.provider,
        "model": config.mistral_model
        if config.provider == "mistral"
        else config.ollama_model,
        "schedule": f"{config.hour:02d}:{config.minute:02d} ({config.timezone})",
        "feeds": [{"url": url, "name": name} for url, name in config.feeds],
        **status,
    }


@app.get("/api/editions")
async def api_editions() -> list[dict]:
    return list_editions(config.db_path)


@app.get("/api/editions/{edition_id}")
async def api_edition(edition_id: int) -> dict:
    edition = get_edition(config.db_path, edition_id)
    if edition is None:
        raise HTTPException(status_code=404, detail="Édition introuvable")
    return edition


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


@app.post("/api/generate")
async def api_generate() -> dict:
    if generation_lock.locked():
        raise HTTPException(status_code=409, detail="Une génération est déjà en cours")
    asyncio.create_task(_scheduled_generation())
    return {"started": True}


app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
