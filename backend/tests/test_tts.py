"""Tests du briefing vocal Piper (synthèse locale, cache WAV, repli)."""

from unittest.mock import patch

import pytest
from app.tts import (
    TTSError,
    TTSUnavailable,
    _clean_for_speech,
    _run_piper,
    build_briefing_text,
    synthesize_briefing,
)


def test_build_briefing_text_headline_and_essential():
    edition = {
        "id": 7,
        "headline": "Le monde en ébullition",
        "essential": ["Point un", "Point deux", "Point trois"],
    }
    text = build_briefing_text(edition)
    assert text.startswith("Le monde en ébullition")
    assert "Point un" in text and "Point trois" in text


def test_build_briefing_text_empty_edition():
    text = build_briefing_text({"id": 1})
    assert text  # au moins un titre de repli
    assert "édition" in text.lower()


def test_clean_for_speech_strips_markdown_and_quotes():
    cleaned = _clean_for_speech("## Titre **gras** « citation »  avec   espaces")
    assert "*" not in cleaned and "#" not in cleaned
    assert '"' in cleaned
    assert "  " not in cleaned


def test_run_piper_success_returns_wav():
    def fake_run(command, **kwargs):
        assert command[0] == "piper"
        assert "--model" in command
        assert command[command.index("--output_file") + 1] == "-"
        assert kwargs["input"] == b"Bonjour le monde"

        class Result:
            stdout = b"RIFFfake-wav-data"

        return Result()

    with patch("app.tts.subprocess.run", fake_run):
        assert (
            _run_piper("Bonjour le monde", "/data/piper/voice.onnx")
            == b"RIFFfake-wav-data"
        )


def test_run_piper_not_installed():
    with (
        patch("app.tts.subprocess.run", side_effect=FileNotFoundError()),
        pytest.raises(TTSUnavailable),
    ):
        _run_piper("texte", "/data/piper/voice.onnx")


def test_run_piper_no_voice_configured():
    with pytest.raises(TTSUnavailable):
        _run_piper("texte", "")


def test_run_piper_failure_raises_tts_error():
    import subprocess

    error = subprocess.CalledProcessError(1, "piper")
    error.stderr = b"model not found"
    with (
        patch("app.tts.subprocess.run", side_effect=error),
        pytest.raises(TTSError, match="model not found"),
    ):
        _run_piper("texte", "/data/piper/voice.onnx")


def test_synthesize_uses_cache(tmp_path):
    edition = {"id": 42, "headline": "H", "essential": []}
    cache_dir = tmp_path / "tts"
    cache_dir.mkdir()
    (cache_dir / "briefing_42.wav").write_bytes(b"RIFFcached")
    assert synthesize_briefing(edition, "/v.onnx", tmp_path) == b"RIFFcached"


def test_synthesize_runs_piper_and_caches(tmp_path):
    edition = {"id": 43, "headline": "H", "essential": []}

    def fake_run(command, **kwargs):
        class Result:
            stdout = b"RIFFfresh"

        return Result()

    with patch("app.tts.subprocess.run", fake_run):
        wav = synthesize_briefing(edition, "/v.onnx", tmp_path)
    assert wav == b"RIFFfresh"
    assert (tmp_path / "tts" / "briefing_43.wav").read_bytes() == b"RIFFfresh"
