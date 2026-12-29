import json
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from router import main, speech


def request_body(body):
    async def receive():
        return {"type": "http.request", "body": json.dumps(body).encode(), "more_body": False}
    return Request({"type": "http"}, receive)


@pytest.mark.asyncio
@pytest.mark.parametrize("body", [None, [], {"backend": []}, {"backend": "kokoro", "text": 12},
                                      {"backend": "kokoro", "text": "test", "rate": "nan"},
                                      {"backend": "kokoro", "text": "test", "rate": 10**400}])
async def test_invalid_speech_dispatch_is_a_client_error(body):
    with pytest.raises(HTTPException) as exc:
        await main._tts_synthesize_bytes(body)
    assert exc.value.status_code == 400


@pytest.mark.asyncio
@pytest.mark.parametrize("backend", ["openai", "elevenlabs"])
async def test_disabled_speech_backend_cannot_be_called_directly(monkeypatch, backend):
    synth = AsyncMock()
    monkeypatch.setattr(speech, "synthesize_cloud", synth)
    monkeypatch.setattr(main, "_load_toggles", lambda: {f"tts_{backend}": False})
    with pytest.raises(HTTPException) as exc:
        await main._tts_synthesize_bytes({"backend": backend, "text": "test"})
    assert exc.value.status_code == 403
    synth.assert_not_awaited()


@pytest.mark.asyncio
async def test_cloud_payload_reaches_metered_adapter_and_preserves_budget_error(monkeypatch):
    monkeypatch.setattr(main, "_load_toggles", lambda: {"tts_openai": True})
    monkeypatch.setattr(main.settings, "openai_api_key", "test-key")
    synth = AsyncMock(return_value=(b"audio", "audio/wav"))
    monkeypatch.setattr(speech, "synthesize_cloud", synth)
    body = {"text": "test", "backend": "openai", "model": speech.REALTIME_MODEL,
            "voice": "marin", "instructions": "Calm", "max_output_tokens": 32}
    assert await main._tts_synthesize_bytes(body) == (b"audio", "audio/wav")
    assert synth.call_args.args == (body,)
    assert synth.call_args.kwargs["openai_key"] == "test-key"
    synth.side_effect = HTTPException(429, "budget")
    with pytest.raises(HTTPException) as exc:
        await main._tts_synthesize_bytes(body)
    assert exc.value.status_code == 429


@pytest.mark.asyncio
async def test_batch_forwards_model_controls_without_inserting_openai_voice(monkeypatch):
    synth = AsyncMock(return_value=(b"audio", "audio/wav"))
    monkeypatch.setattr(main, "_tts_synthesize_bytes", synth)
    await main.tts_batch(request_body({"backend": "elevenlabs", "model": "eleven_v4",
        "voice_settings": {"clone_strength": 0.2}, "items": [{"text": "One"}, {"text": "Two", "voice": "account-id"}]}))
    first, second = [call.args[0] for call in synth.await_args_list]
    assert first["model"] == "eleven_v4"
    assert first["voice_settings"] == {"clone_strength": 0.2}
    assert "voice" not in first
    assert second["voice"] == "account-id"


@pytest.mark.asyncio
async def test_discovery_uses_package_metadata_without_importing_model(monkeypatch):
    import importlib
    import importlib.util
    monkeypatch.setattr(importlib.util, "find_spec", lambda _: object())
    monkeypatch.setattr(importlib, "import_module", lambda _: pytest.fail("Discovery must not import Kokoro"))
    result = await main.tts_backends()
    assert next(b for b in result["backends"] if b["name"] == "kokoro")["available"]


@pytest.mark.asyncio
async def test_csv_speech_controls_normalize_at_csv_boundary(monkeypatch):
    seen = []

    async def synth(body):
        seen.append(body)
        parsed = speech.parse_request(body)
        assert parsed.rate == 1.0 and parsed.max_output_tokens == 100
        return b"audio", "audio/wav"

    monkeypatch.setattr(main, "_tts_synthesize_bytes", synth)
    result = await main.tts_batch(request_body({"backend": "openai", "model": speech.REALTIME_MODEL,
        "csv": "name,text,rate,max_output_tokens\nwelcome,Hi,1.0,100\nbad,Hello,no,100"}))
    assert result["items"][0]["ok"] is True
    assert result["items"][1]["ok"] is False
    assert len(seen) == 1
    assert seen[0]["rate"] == 1.0
    assert seen[0]["max_output_tokens"] == 100


@pytest.mark.asyncio
async def test_json_batch_does_not_coerce_numeric_strings(monkeypatch):
    async def synth(body):
        speech.parse_request(body)
        pytest.fail("JSON numeric strings must be rejected")

    monkeypatch.setattr(main, "_tts_synthesize_bytes", synth)
    result = await main.tts_batch(request_body({"backend": "openai", "model": speech.REALTIME_MODEL,
        "items": [{"text": "Hi", "rate": "1.0"}]}))
    assert result["items"][0]["ok"] is False
    assert "rate must be a number" in result["items"][0]["error"]
