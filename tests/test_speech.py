"""Speech transport contract tests: no synthesis, model imports or paid calls."""
import asyncio
import base64
from datetime import date
import io
import json
import wave

import httpx
import pytest
from fastapi import HTTPException

from router import speech

_REAL_RESERVE = speech.spend_guard.reserve


@pytest.fixture(autouse=True)
def speech_boundary(monkeypatch):
    monkeypatch.setattr(speech, "_today", lambda: date(2026, 12, 28))
    monkeypatch.setattr(speech.policy, "require_inference_allowed", lambda *a: None)
    monkeypatch.setenv("MULLM_TTS_ELEVENLABS_USD_PER_1000_CHARS", "0.30")
    reservations = []
    monkeypatch.setattr(speech.spend_guard, "reserve", lambda amount: reservations.append(amount))
    return reservations


def realtime(**overrides):
    return {"text": "Read this line.", "backend": "openai", "model": speech.REALTIME_MODEL,
            "voice": "marin", **overrides}


def eleven(**overrides):
    return {"text": "Welcome.", "backend": "elevenlabs", "voice": "test_voice-123", **overrides}


@pytest.mark.parametrize("body", [
    None, [], {"text": 123}, {"text": ""}, {"text": "x" * 4097},
    realtime(backend=[]), realtime(backend={}),
    realtime(rate=float("nan")), realtime(rate=True), realtime(rate=2), realtime(rate=10 ** 400),
    realtime(max_output_tokens=True), realtime(max_output_tokens=4097),
    realtime(instructions="x" * 1001), realtime(text="\ud800"),
    realtime(voice="nova"), realtime(voice_settings={"style": 0.5}),
    realtime(base_url="https://example.org"), realtime(model="arbitrary"),
    eleven(voice="../voices?key=secret"), eleven(voice="https://example.org"),
    eleven(voice="voice%2Fother"), eleven(voice="voicé"), eleven(voice=""),
    eleven(rate=1.5), eleven(rate="1"), eleven(voice_settings={"speed": 1}),
    eleven(voice_settings={"style": True}), eleven(voice_settings={"style": 2}),
    eleven(instructions="whisper"), eleven(voice_settings={"clone_strength": 0.5}),
    eleven(model="eleven_v4", voice_settings={"style": 0.25}),
    eleven(model="eleven_v4", voice_settings={"use_speaker_boost": True}),
    eleven(model="eleven_v4", rate=1.1), eleven(model="eleven_v4_turbo"),
])
def test_invalid_inputs_rejected_before_dispatch(body):
    with pytest.raises(HTTPException) as exc:
        speech.parse_request(body)
    assert exc.value.status_code == 400


def test_legacy_retirement_is_explicit_and_metadata_tracks_it(monkeypatch):
    body = {"text": "hello"}
    assert speech.parse_request(body, today=date(2027, 1, 5)).model == "tts-1"
    with pytest.raises(HTTPException) as exc:
        speech.parse_request(body, today=date(2027, 1, 6))
    assert exc.value.status_code == 410
    assert "Explicitly select" in exc.value.detail
    monkeypatch.setattr(speech, "_today", lambda: date(2027, 1, 6))
    metadata = speech.provider_metadata("openai")
    assert [m["id"] for m in metadata["models"]] == [speech.REALTIME_MODEL]
    assert metadata["default_model"] == ""  # A wording change requires explicit selection.
    assert speech.parse_request(realtime()).model == speech.REALTIME_MODEL


def test_provider_options_and_reservation_bounds():
    request = speech.parse_request(eleven(model="eleven_v4",
                                          voice_settings={"clone_strength": 0.5, "stability": 0.2}))
    assert request.voice_settings == {"clone_strength": 0.5, "stability": 0.2}
    small = speech.parse_request(realtime(max_output_tokens=10))
    large = speech.parse_request(realtime(text="你好", max_output_tokens=100))
    assert speech.reservation_amount(large) > speech.reservation_amount(small) > 0


async def test_privacy_and_budget_block_before_transport(monkeypatch):
    def forbidden():
        raise RuntimeError("Cloud inference disabled")
    monkeypatch.setattr(speech.policy, "require_inference_allowed", forbidden)
    with pytest.raises(RuntimeError, match="Cloud inference disabled"):
        await speech.synthesize_cloud(eleven(), elevenlabs_key="secret")
    monkeypatch.setattr(speech.policy, "require_inference_allowed", lambda: None)
    def no_budget(amount):
        raise speech.spend_guard.BudgetExceededError()
    monkeypatch.setattr(speech.spend_guard, "reserve", no_budget)
    with pytest.raises(HTTPException) as exc:
        await speech.synthesize_cloud(eleven(), elevenlabs_key="secret")
    assert exc.value.status_code == 429


@pytest.mark.parametrize("value", ["", "invalid", "-1", "0", "nan", "inf", "1e308"])
async def test_unpriced_elevenlabs_fails_without_reservation(monkeypatch, speech_boundary, value):
    monkeypatch.setenv("MULLM_TTS_ELEVENLABS_USD_PER_1000_CHARS", value)
    with pytest.raises(HTTPException) as exc:
        await speech.synthesize_cloud(eleven(), elevenlabs_key="secret")
    assert exc.value.status_code == 503
    assert speech_boundary == []
    assert not speech.provider_metadata("elevenlabs")["budget_configured"]


def mock_http(monkeypatch, handler):
    client = httpx.AsyncClient
    options = []
    def factory(**kwargs):
        options.append(kwargs)
        return client(transport=httpx.MockTransport(handler), **kwargs)
    monkeypatch.setattr(speech.httpx, "AsyncClient", factory)
    return options


async def test_elevenlabs_request_is_validated_and_metered(monkeypatch, speech_boundary):
    def handler(request):
        assert speech_boundary and speech_boundary[0] > 0
        assert request.url.host == "api.elevenlabs.io"
        assert request.url.path == "/v1/text-to-speech/test_voice-123"
        assert request.url.params["output_format"] == "mp3_44100_128"
        data = json.loads(request.content)
        assert data["model_id"] == "eleven_multilingual_v2"
        assert data["voice_settings"] == {"style": 0.3, "speed": 1.1}
        return httpx.Response(200, content=b"ID3mock-audio")
    options = mock_http(monkeypatch, handler)
    audio, media = await speech.synthesize_cloud(
        eleven(rate=1.1, voice_settings={"style": 0.3}), elevenlabs_key="secret")
    assert (audio, media) == (b"ID3mock-audio", "audio/mpeg")
    assert options[0]["follow_redirects"] is False and options[0]["trust_env"] is False


async def test_eleven_v4_omits_unsupported_speed(monkeypatch):
    def handler(request):
        data = json.loads(request.content)
        assert data["model_id"] == "eleven_v4"
        assert data["voice_settings"] == {"stability": 0.3}
        return httpx.Response(200, content=b"ID3mock-audio")
    mock_http(monkeypatch, handler)
    await speech.synthesize_cloud(eleven(model="eleven_v4", voice_settings={"stability": 0.3}), elevenlabs_key="secret")


@pytest.mark.parametrize("status", [301, 302, 307, 400, 401, 429, 500])
async def test_http_error_never_redirects_or_exposes_provider_body(monkeypatch, status, speech_boundary):
    requests = []
    def handler(request):
        requests.append(request)
        return httpx.Response(status, text="secret private text", headers={"Location": "https://example.org"})
    mock_http(monkeypatch, handler)
    with pytest.raises(HTTPException) as exc:
        await speech.synthesize_cloud(eleven(), elevenlabs_key="secret")
    assert exc.value.status_code == 502
    assert "secret" not in exc.value.detail and "private" not in exc.value.detail
    assert len(requests) == len(speech_boundary) == 1


async def test_response_limit_and_type_are_enforced(monkeypatch):
    monkeypatch.setattr(speech, "MAX_AUDIO_BYTES", 10)
    mock_http(monkeypatch, lambda _: httpx.Response(200, content=b"ID3" + b"a" * 10))
    with pytest.raises(HTTPException, match="audio size limit"):
        await speech.synthesize_cloud(eleven(), elevenlabs_key="secret")


async def test_failed_speech_debits_persistent_shared_budget(monkeypatch, tmp_path):
    monkeypatch.setattr(speech.spend_guard, "reserve", _REAL_RESERVE)
    monkeypatch.setattr(speech.spend_guard, "LEDGER_PATH", tmp_path / "speech.sqlite3")
    monkeypatch.setattr(speech.spend_guard.settings, "budget_hard", 0.02)
    monkeypatch.setattr(speech.policy, "effective_daily_limit", lambda: 0.02)
    monkeypatch.setattr(speech.policy, "effective_weekly_limit", lambda: 0.02)
    monkeypatch.setenv("MULLM_TTS_ELEVENLABS_USD_PER_1000_CHARS", "1.0")
    dispatched = []
    def handler(request):
        dispatched.append(request)
        return httpx.Response(500, text="ambiguous generation failure")
    mock_http(monkeypatch, handler)
    with pytest.raises(HTTPException) as first:
        await speech.synthesize_cloud(eleven(), elevenlabs_key="secret")
    assert first.value.status_code == 502
    with pytest.raises(HTTPException) as second:
        await speech.synthesize_cloud(eleven(), elevenlabs_key="secret")
    assert second.value.status_code == 429
    assert len(dispatched) == 1


async def test_legacy_voice_and_format_contract(monkeypatch):
    def handler(request):
        assert request.url == "https://api.openai.com/v1/audio/speech"
        data = json.loads(request.content)
        assert data == {"model": "tts-1", "input": "Hi", "voice": "nova", "speed": 1.0, "response_format": "wav"}
        return httpx.Response(200, content=b"RIFF0000WAVE")
    mock_http(monkeypatch, handler)
    assert await speech.synthesize_cloud({"text": "Hi", "voice": "nova", "format": "wav"}, openai_key="secret") == (b"RIFF0000WAVE", "audio/wav")


class FakeSocket:
    def __init__(self, events):
        self.events = iter(events)
        self.sent = []
        self.closed = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        self.closed = True

    async def send(self, data):
        self.sent.append(json.loads(data))

    async def recv(self):
        item = next(self.events)
        if isinstance(item, Exception):
            raise item
        return json.dumps(item)


def ws_events(status="completed", response_id="r1"):
    return [{"type": "session.created"}, {"type": "session.updated"},
            {"type": "response.created", "response": {"id": "r1"}},
            {"type": "response.output_audio.delta", "response_id": "r1", "delta": base64.b64encode(b"\0\0\1\0").decode()},
            {"type": "response.done", "response": {"id": response_id, "status": status}}]


def mock_ws(monkeypatch, events, reservations):
    socket = FakeSocket(events)
    connections = []
    def connector(url, **kwargs):
        assert reservations
        connections.append((url, kwargs))
        return socket
    monkeypatch.setattr(speech, "_realtime_connector", lambda: (connector, True))
    return socket, connections


async def test_realtime_bounded_audio_and_request_contract(monkeypatch, speech_boundary):
    socket, connections = mock_ws(monkeypatch, ws_events(), speech_boundary)
    audio, media = await speech.synthesize_cloud(realtime(instructions="Speak gently.", max_output_tokens=100), openai_key="secret")
    assert media == "audio/wav"  # Never mislabeled as MP3 without conversion.
    with wave.open(io.BytesIO(audio)) as wav:
        assert (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) == (24000, 1, 2)
        assert wav.readframes(2) == b"\0\0\1\0"
    url, options = connections[0]
    assert url == f"wss://api.openai.com/v1/realtime?model={speech.REALTIME_MODEL}"
    assert "secret" not in url and options["proxy"] is None
    assert options["additional_headers"] == {"Authorization": "Bearer secret"}
    assert options["max_size"] == 1024 * 1024
    assert not options["logger"].isEnabledFor(50)
    session, response = socket.sent[0]["session"], socket.sent[1]["response"]
    assert session["max_output_tokens"] == response["max_output_tokens"] == 100
    assert response["tools"] == [] and response["tool_choice"] == "none"
    assert response["conversation"] == "none" and "Speak gently." in response["instructions"]
    assert socket.closed and len(speech_boundary) == 1


@pytest.mark.parametrize("events", [
    ws_events(status="incomplete"), ws_events(response_id="other"),
    [{"type": "error", "error": {"message": "secret"}}],
    ws_events()[:3] + [{"type": "response.output_audio.delta", "response_id": "other", "delta": "AA=="}],
    ws_events()[:3] + [{"type": "response.output_audio.delta", "response_id": "r1", "delta": "not base64"}],
    ws_events()[:3] + [RuntimeError("secret")],
])
async def test_realtime_failures_retain_reservation(monkeypatch, events, speech_boundary):
    socket, _ = mock_ws(monkeypatch, events, speech_boundary)
    with pytest.raises(HTTPException) as exc:
        await speech.synthesize_cloud(realtime(), openai_key="secret")
    assert exc.value.status_code == 502 and "secret" not in exc.value.detail
    assert len(speech_boundary) == 1 and socket.closed


async def test_realtime_audio_limit_closes_transport(monkeypatch, speech_boundary):
    socket, _ = mock_ws(monkeypatch, ws_events(), speech_boundary)
    monkeypatch.setattr(speech, "MAX_AUDIO_BYTES", 2)
    with pytest.raises(HTTPException, match="audio size limit"):
        await speech.synthesize_cloud(realtime(), openai_key="secret")
    assert socket.closed and len(speech_boundary) == 1


async def test_realtime_timeout_closes_connection_and_keeps_charge(monkeypatch, speech_boundary):
    socket, _ = mock_ws(monkeypatch, [], speech_boundary)
    async def stalled():
        await asyncio.sleep(30)
    monkeypatch.setattr(socket, "recv", stalled)
    monkeypatch.setattr(speech, "REQUEST_TIMEOUT", 0.01)
    with pytest.raises(HTTPException) as exc:
        await speech.synthesize_cloud(realtime(), openai_key="secret")
    assert exc.value.status_code == 504
    assert socket.closed and len(speech_boundary) == 1


async def test_realtime_client_cancellation_does_not_refund(monkeypatch, speech_boundary):
    socket, _ = mock_ws(monkeypatch, [], speech_boundary)
    started = asyncio.Event()
    async def stalled():
        started.set()
        await asyncio.sleep(30)
    monkeypatch.setattr(socket, "recv", stalled)
    task = asyncio.create_task(speech.synthesize_cloud(realtime(), openai_key="secret"))
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert socket.closed and len(speech_boundary) == 1


def test_websocket_transport_rejects_redirects_without_network():
    connector, _ = speech._realtime_connector()
    redirect = RuntimeError("redirect to another origin")
    assert connector.process_redirect(None, redirect) is redirect
