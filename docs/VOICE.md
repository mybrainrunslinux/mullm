# Voice in muLLM 1.1

Provider documentation checked December 28, 2026. The adapters below have mocked
transport tests; this development work did not generate audio, call a paid API,
download models, or measure voice quality on real hardware.

## What is available

| Surface | Current behavior |
| --- | --- |
| Chat microphone | Browser `SpeechRecognition` / `webkitSpeechRecognition`; live words appear in a separate preview, then final words append to the composer for review. Dictation never submits automatically. |
| Chat read-aloud | Browser `speechSynthesis`, with existing voice/persona controls and chunking. It does not yet use Voice Studio's provider/model selection. |
| Voice Studio (`/tts`) | Browser voices, local Kokoro, OpenAI, ElevenLabs; single speech files and existing batch export. Provider selection remains explicit, with local Kokoro preferred when available. |
| Local Kokoro | Existing in-process CPU default or operator-configured sidecar; optional MP3 conversion with ffmpeg. Opening Voice Studio no longer starts a warm-up synthesis. |
| Paid speech | Shared privacy policy and persistent spend reservations apply before provider dispatch. No automatic provider fallback or retries. |

Browser speech APIs do **not** guarantee offline operation. The browser may send
microphone audio or synthesis text to its vendor. muLLM's server-side local-only
policy cannot govern those browser services. The current server has no general
audio-file transcription endpoint; selecting OpenAI for Voice Studio does not
enable OpenAI transcription for the chat microphone.

Chat preserves existing typed text, including edits made while dictation is
running. If the user switches chats before recognition ends, the transcript stays
in the preview for manual copying instead of entering another conversation's
draft. Missing browser support, microphone denial, service errors and empty
recognition show a visible status while typing remains available. The [browser
API documentation](https://developer.mozilla.org/en-US/docs/Web/API/SpeechRecognition)
describes its limited availability and possible server-based recognition.

## OpenAI migration: January 6, 2027

OpenAI is shutting down `tts-1`, `tts-1-hd`, and `gpt-4o-mini-tts` on **January 6,
2027**. Its replacement, `gpt-realtime-2.1-mini`, uses the Realtime API and cannot
be substituted into `/v1/audio/speech`. See the [speech guide](https://developers.openai.com/api/docs/guides/text-to-speech)
and [deprecation notice](https://developers.openai.com/api/docs/deprecations).

muLLM keeps the existing `tts-1` default until that date. Afterwards, requests
that omit a model or explicitly choose either legacy model receive an actionable
410 response before dispatch. Voice Studio requires an explicit new model choice.
The new Realtime option uses the existing WebSocket dependency, supports delivery
instructions and `marin`/`cedar` voices, and returns 24 kHz mono WAV. It exposes no
tools, microphone input, persistent conversation, custom endpoint, or autonomous
actions. It is a bounded single speech response, not a voice-agent session.

**Realtime speech can depart from the source text even when prompted to read
verbatim.** Review the complete recording when exact wording matters; use a
dedicated TTS backend for that workflow. This is an upstream behavior difference,
not something a prompt can guarantee away. OpenAI also requires disclosure that
the voice is AI-generated; Voice Studio displays this.

Example request body for `/api/tts/synth` (sending it incurs cloud usage):

```json
{
  "backend": "openai",
  "model": "gpt-realtime-2.1-mini",
  "text": "The report is ready for review.",
  "voice": "marin",
  "instructions": "Use a calm, clear tone.",
  "rate": 1.0,
  "max_output_tokens": 1024,
  "format": "wav"
}
```

`rate` is 0.25–1.5 for Realtime; `max_output_tokens` is 1–4096 (default 4096).
The server rejects incomplete responses instead of exporting a silently cut-off
recording. MP3 requests may return WAV when no conversion is performed; always
use the response Content-Type, as Voice Studio and batch filenames do. Realtime
voices differ from legacy voices: `fable`, `nova`, and `onyx` cannot migrate.
See the [Realtime conversation guide](https://developers.openai.com/api/docs/guides/realtime-conversations)
and [event schema](https://developers.openai.com/api/reference/resources/realtime/client-events).

## ElevenLabs models and controls

The old English-only `eleven_monolingual_v1` request is replaced by the stable
`eleven_multilingual_v2` default. Explicit choices include `eleven_flash_v2_5`,
`eleven_v3`, and `eleven_v4`, verified in the [model catalog](https://elevenlabs.io/docs/overview/models).
This is compatibility support, not a measured ranking of voice quality.

Voice Studio accepts an account voice ID as well as refreshed presets; presets
are examples, not a guarantee of account access. New library/clone voices do not
need a muLLM release. The HTTP adapter validates IDs as ASCII letters, digits,
underscore and dash; IDs cannot change the fixed provider URL.

For v2/v3, muLLM accepts `rate` from 0.7–1.2. Optional `voice_settings` accepts `stability`,
`similarity_boost`, `style`, and `use_speaker_boost`; `clone_strength` is limited
to v4 models and compatible professional voices. V4 accepts stability,
similarity and clone strength only: keep `rate` at 1.0; speed is omitted from
its provider payload. Use v3/v4 audio tags in the script for
expressive delivery. Separate `instructions` are rejected for ElevenLabs rather
than silently ignored or spoken as script text. See the [conversion schema](https://elevenlabs.io/docs/api-reference/text-to-speech/convert)
and [delivery guidance](https://elevenlabs.io/docs/overview/capabilities/text-to-speech/best-practices).

V4's control restrictions are documented in the [v4 guide](https://elevenlabs.io/docs/overview/capabilities/text-to-speech/eleven-v4).
V4 Turbo remains a follow-up: ElevenLabs documents its separate Text-to-Dialogue
WebSocket workflow, not a drop-in HTTP model change. See [streaming transports](https://github.com/elevenlabs/plugin/blob/main/skills/general/text-to-speech/references/streaming.md).

MP3 uses `mp3_44100_128`; WAV uses `wav_24000`. Account restrictions can still
cause provider rejection. No audio effects, cloning enrollment, or additional
regional endpoints are enabled by this change.

## Cost and transport boundaries

Set the existing API key and backend toggle. For ElevenLabs, also set
`MULLM_TTS_ELEVENLABS_USD_PER_1000_CHARS` to an operator-verified positive USD
ceiling covering the enabled models **and licensed voices on your plan**. Missing
or invalid pricing blocks dispatch. This is an operational ceiling, not a current
price quote; review it when account terms change. See [ElevenLabs pricing](https://elevenlabs.io/pricing/api).

Reservations intentionally overestimate UTF-8 input size and retain 2× headroom.
OpenAI legacy reservations use the published $15/$30 per million-character
rates; Realtime uses $0.60 per million text input tokens and the higher $20
audio-output rate for every possible output token. Sources: [TTS-1 pricing](https://developers.openai.com/api/docs/models/tts-1)
and [Realtime Mini pricing](https://developers.openai.com/api/docs/models/gpt-realtime-2.1-mini).
Provider prices can change; review these constants during model updates.

All speech reservations currently remain charged, including successful calls,
timeouts, cancellation, and ambiguous provider failures. They represent a
conservative budget debit, **not an invoice reconciliation**. Speech endpoints
share the existing `direct` session ledger; global daily/weekly limits also
apply. This is not per-household-user or per-tenant billing isolation. Future
tenant accounting must use authenticated identity, not a caller-supplied session
label that resets their budget.

Cloud requests use fixed TLS endpoints, no redirects or environment proxies,
validated models/options, a 90-second total timeout, and a 12 MiB audio limit.
Realtime adds bounded events, frame size, queue size, output tokens and connection
time. Credentials stay in headers and provider error bodies are not exposed.
Cloud calls are not currently admitted through the local text/GPU queue.
Stopping browser playback aborts the fetch; it does not guarantee that a provider
has stopped billable work.

## Next inbound and read-aloud work

1. Consider an explicit hands-free preference only after draft-first dictation is
   validated on supported browsers. Transcripts are untrusted user input and
   must not acquire extra tool permissions; automatic submission is currently off.
2. Share an explicit read-aloud preference between chat and Voice Studio,
   preserving local-only operation and distinguishing exact narration from
   conversational speech. Test cancellation across chunks before enabling
   automatic cloud narration.
3. Add a bounded file-upload transcription contract before live microphone
   streaming: validate actual media, duration/size, language and retention;
   reserve cost before dispatch; return editable text. Do not accept arbitrary
   fetch URLs for user audio.

For a future OpenAI file adapter, current documentation recommends `gpt-transcribe`.
Older Whisper/4o transcription models and the translations endpoint retire
February 26, 2027; avoid starting a fresh integration with them. See [file transcription](https://developers.openai.com/api/docs/guides/speech-to-text).
ElevenLabs lists `scribe_v3` and `scribe_v3_live` for recorded/live recognition;
its integrated voice-agent products are separate from this speech adapter.

## Alternatives worth evaluating

These are researched candidates, **not implemented adapters**. Compare the same
scripts, numbers, names, languages and interruptions; measure pronunciation
errors, time to first audio, total latency and actual charges before choosing.

| Candidate | Useful experiment | Integration boundary |
| --- | --- | --- |
| [Cartesia Sonic 3.6](https://docs.cartesia.ai/build-with-cartesia/tts-models/latest) | Narration fidelity, conversational prosody, 44-language coverage. A dated `sonic-3.6-2026-08-27` snapshot makes comparison reproducible. | Separate REST/streaming transport, voice IDs and metering; do not assume OpenAI compatibility. |
| [Deepgram Aura-2](https://developers.deepgram.com/docs/tts-models) | Low-latency narration with named voice/language models such as `aura-2-thalia-en`. | A separate `/v1/speak` adapter and costs; assess alongside inbound recognition only after the upload contract exists. |
| [Gemini 3.8 Flash TTS / Flash-Lite TTS](https://aistudio.google.com/docs/speech-generation) | Exact transcript workflows, structured delivery controls and multi-speaker generation. | Requires the `v1beta` speech workflow; do not treat the ordinary text model as a TTS endpoint or force an SDK migration. REST can be assessed independently. |

No vendor latency/quality claim in this document is a muLLM benchmark.
