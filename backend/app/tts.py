"""Briefing vocal : synthèse locale avec Piper (voix neuronale), sans cloud.

Piper (https://github.com/rhasspy/piper) est un moteur de synthèse neuronal
ultra-léger qui tourne sur CPU : des voix françaises bien plus naturelles que
les voix « espeak » des navigateurs sous Linux. Optionnel : si Piper n'est pas
installé ou PIPER_VOICE non renseigné, l'interface retombe sur la synthèse du
navigateur (comportement historique).
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

PIPER_TIMEOUT = 120
BRIEFING_MAX_CHARS = 4000


class TTSUnavailable(Exception):
    """Piper n'est pas installé (binaire introuvable)."""


class TTSError(Exception):
    """Piper est installé mais la synthèse a échoué."""


def build_briefing_text(edition: dict) -> str:
    """Construit le texte du briefing : titre + l'essentiel (server-side)."""
    parts = [str(edition.get("headline") or "Votre édition du jour")]
    for point in (edition.get("essential") or [])[:4]:
        parts.append(str(point))
    return _clean_for_speech(". ".join(parts))


def _clean_for_speech(text: str) -> str:
    """Retire les symboles gênants à l'oral (markdown, guillemets codés…)."""
    text = re.sub(r"[*_#`>]", "", text)
    text = text.replace("«", '"').replace("»", '"')
    text = re.sub(r"\s+", " ", text).strip()
    return text[:BRIEFING_MAX_CHARS]


def _wav_cache_path(data_dir: Path, edition_id: int) -> Path:
    return Path(data_dir) / "tts" / f"briefing_{edition_id}.wav"


def synthesize_briefing(edition: dict, voice: str, data_dir: Path) -> bytes:
    """Synthétise (ou relit depuis le cache) le briefing WAV d'une édition."""
    edition_id = int(edition.get("id") or 0)
    cache = _wav_cache_path(data_dir, edition_id)
    if edition_id > 0 and cache.is_file():
        try:
            return cache.read_bytes()
        except OSError:
            pass  # cache illisible : on resynthétise
    text = build_briefing_text(edition)
    wav = _run_piper(text, voice)
    if edition_id > 0:
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_bytes(wav)
        except OSError:
            pass  # cache en échec : le son a déjà été produit
    return wav


def _run_piper(text: str, voice: str) -> bytes:
    if not voice:
        raise TTSUnavailable("PIPER_VOICE non configurée")
    command = [
        "piper",
        "--model",
        str(voice),
        "--output_file",
        "-",
        # petite respiration entre les phrases : plus naturel à l'écoute
        "--sentence-silence",
        "0.2",
    ]
    try:
        result = subprocess.run(
            command,
            input=text.encode("utf-8"),
            capture_output=True,
            timeout=PIPER_TIMEOUT,
            check=True,
        )
    except FileNotFoundError as exc:
        raise TTSUnavailable(
            "Piper n'est pas installé dans le conteneur (INSTALL_PIPER=true)"
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise TTSError("Synthèse Piper trop lente (délai dépassé)") from exc
    except subprocess.CalledProcessError as exc:
        tail = (exc.stderr or b"").decode("utf-8", "replace").strip()[-300:]
        raise TTSError(f"Piper a échoué : {tail or 'erreur inconnue'}") from exc
    wav = result.stdout
    if not wav.startswith(b"RIFF"):
        raise TTSError("Sortie Piper inattendue (WAV invalide)")
    return wav
