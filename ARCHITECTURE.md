# muLLM architecture

This describes the 1.1 development branch. Research percentages and timings in
older material are workload measurements, not serving guarantees. Current
configuration is defined in `router/config.py`; provider qualification and
pricing assumptions are recorded in [docs/MODELS.md](docs/MODELS.md).

## Query path

muLLM is a local-first router with a large existing tool collection, browser
pages, a coding harness, orchestrate mode and Software Factory. These surfaces
share routing components but have different execution and authorization contracts.

```mermaid
flowchart TD
    Client[Chat, CLI, coding harness, Factory] --> API[FastAPI: default port 6856]
    API --> Policy[Authentication, request controls and deadline]
    Policy --> GT[Deterministic groundtruth / eligible live lookup]
    GT -->|unresolved| Classify[Configured intent classifier]
    Classify --> Budget[Policy, budget and explicit tier override]
    Budget --> Cache[Eligible semantic cache lookup]
    Cache -->|miss| Select[Scorer / configured tier selection]
    Select --> Queue[Bounded local text queue]
    Queue --> Local[Configured local runner]
    Select --> Reserve[Persistent paid-call reservation]
    Local -->|quality escalation permitted| Reserve
    Reserve --> Cloud[Configured cloud adapter]
    Local --> Result[Result, scoring and eligible cache update]
    Cloud --> Result
    GT -->|resolved| Result
    Cache -->|hit| Result
```

`router/tiers.py::execute_pipeline` owns routing. An explicit tier bypasses
normal selection; budget exhaustion/local-only policy forces local inference.
Weather lookup is conditional and skipped by local-only policy. Freshness-sensitive
requests bypass ordinary cache reuse. Cache similarity defaults to 0.98.

`/query` has a configured deadline capped at 29 seconds and a concurrent-request
limit. Its deadline includes queue waiting. The new local queue is shared within
one process, limits waiting and active work, and schedules sessions fairly.
Congestion produces a retryable error rather than paid fallback. See
[queue controls and limits](docs/QUEUEING.md); these are not distributed GPU leases.

Cloud escalation from local failures/quality checks requires the request's
permission. Provider selection may also follow an explicit tier or configured
routing strategy. Local GPU use has hardware and power costs even when API spend
is zero. API spend and complete workflow Cost-of-Pass are different measures.

## State, accounting and execution modes

| Component | Existing responsibility | Boundary |
| --- | --- | --- |
| `router/cache.py`, `router/storage.py` | Semantic cache facade and storage backends | SQLite is the lightweight default; optional backends must be configured |
| `router/spend_guard.py` | Atomic SQLite reservations and settlement for metered calls | Uncertain failed/cancelled paid calls keep their reservation; provider-specific fees need supported accounting |
| `router/scorer.py` | Tier selection, scoring and summaries | Some summaries are process-local; they are not a replacement for the persistent spend ledger |
| `router/orchestrator.py` | Plan/execute/repair repository tasks with verification and checkpoints | User-selected apply/self-update controls still apply |
| `router/factory.py`, `router/factory_api.py` | Contracts, isolated worktrees, acceptance gates, reports, human decisions and expiring inference leases | A server restart does not reconstruct a dead worker; interrupted external effects require reconciliation |
| `router/repo_guidance.py` | Scoped AGENTS.md and explicitly selected skills with source hashes | Context cannot enlarge writable paths, spending or execution permissions |
| `router/inference_queue.py` | Local text admission across callers of one process | Not authenticated tenant quotas, a shared cluster broker or a speech/image/training queue |

Factory protects acceptance files and writable-file allowlists. Human approval
cannot be inferred from timeout. Its worker leases and run history already exist;
future recovery work must preserve those contracts. See
[Software Factory](docs/SOFTWARE_FACTORY.md), [coding modes](docs/CODING_ASSISTANT.md)
and [Cost-of-Pass](docs/COST_OF_PASS.md).

## Client and protocol surfaces

- `/query` returns one routed result. `/query/stream` streams local text and
  supports explicit cancellation while queued or generating.
- `/v1/chat/completions` is a text compatibility adapter. It currently flattens
  message content and emits its completed response as one chunk when streaming
  is requested. It does not implement full tool-call message round trips.
- The existing MCP-named HTTP facade exposes five wrapper tools. Its route names
  alone do not establish conformance to current MCP stdio/Streamable HTTP.
- RPC, capability manifests, application pages and mode-specific tools expose
  different subsets of the product. A page or administrative operation is not
  automatically a model-callable tool.
- [WebMCP](docs/WEBMCP.md) adds an optional browser adapter over three read-only
  inspections. Experimental browser bindings are isolated, default off and
  covered by mocked contracts; live browser qualification remains pending.
- Chat read-aloud and microphone capture use browser speech APIs. Voice Studio
  has separate local/cloud synthesis adapters. See [voice contracts](docs/VOICE.md)
  for provider-specific models, controls, metering and tested scope.

## Trust and deployment

`router/main.py` wires request validation, access middleware and API routes.
Local development and authenticated remote operation differ; do not treat a
same-origin request, a session ID, a skill manifest or a browser tool annotation
as per-user authorization. Untrusted retrieved text and tool output remain data.
New cloud speech calls use fixed provider endpoints, bounded responses and no
redirects. WebMCP inputs never become URLs or commands.

The server defaults to loopback HTTP for local use. Explicit TLS/remote-access
configuration and the container's TLS defaults are separate deployment choices.
The Podman image uses a non-root account and an external runner endpoint.
Cross-platform CI, historical container evidence and outstanding GPU qualification
are documented in [PLATFORM_EVIDENCE.md](docs/PLATFORM_EVIDENCE.md).

SDK and CUDA migrations are deferred in this batch. Source cleanup must remain
Git-reversible; binary/model deletion needs separate explicit authorization.
The staged backlog and release gates are in [MULLM_1_1_PLAN.md](docs/MULLM_1_1_PLAN.md).
