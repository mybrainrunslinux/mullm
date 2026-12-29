# muLLM 1.1: reliable routing for tools and agent workloads

Development plan and implementation ledger, December 28, 2026. Branch: `dev-1.1`, based on
`main` at `7fc0586b3df193d07341736612d16488d5e6d77c` (PR #23).

The release should make muLLM's existing tools, coding harness, and Software
Factory easier to use together, cheaper to operate, and more reliable under
concurrent and interrupted work. Preserve the fast local router and its optional
installation model. The enterprise-software composition research remains a
separate track; small-task benchmark accuracy is not evidence of enterprise
system correctness.

## Implemented development slice

This branch is a reviewable 1.1 foundation, not a released or fully qualified 1.1.
Changes use conventional commits; removed source text is recoverable through Git.
No tracked files or binaries have been deleted, and SDK/CUDA dependencies remain
unchanged. Model weights and running services were not migrated.

| Priority | Implemented | Remaining release work |
| --- | --- | --- |
| Current models | Retired Argon default replaced; Astra 6.3, Sol 6.2, Sonnet/Opus 5.6 and Neon explicit choices, pricing and mocked text contracts | Account/live workload qualification, full tool/multimodal contracts and additional billing modes |
| Existing tool/mode interoperability | Versioned, filtered [capability-group discovery](CAPABILITY_DISCOVERY.md); bundled coding module metadata corrected | Full callable-tool catalog and OpenAI tool-message/incremental streaming support |
| WebMCP standout | [Educational page and opt-in read-only bridge](WEBMCP.md), bounded fixed-origin reads, two isolated browser API bindings | Real experimental-browser qualification; no mutating tools in this slice |
| Repository instructions and skills | [Scoped AGENTS.md and explicit SKILL.md selection](REPOSITORY_GUIDANCE.md), bounded snapshots, provenance and preserved acceptance controls | Broader skill metadata compatibility and native platform validation |
| Household concurrency | [Configurable fair local-text queue](QUEUEING.md), bounded waits, cancellation, aggregate status, no congestion-driven cloud fallback | Authenticated tenant quotas, shared multi-process/multi-cluster ownership and GPU load measurements |
| Small models / replay / specialist groundwork | [Offline comparison](CLASSIFIER_EVALUATION.md) of paired recorded predictions, grouped split checks, abstention and critical errors, observed/estimated separation | Consented real dataset, actual candidate measurements, training/shadow execution and explicit promotion/rollback |
| Voice | [Metered model-aware OpenAI/ElevenLabs adapters and Voice Studio controls](VOICE.md), current voices, explicit Realtime migration | Live voice quality and browser/device checks; inbound cloud transcription and alternative transports remain follow-up |
| Cleanup 1: contracts and documentation | Architecture/agent guidance corrected; module/package description aligned; paid speech reservations added | Complete reconciliation of process-local summaries and persistent accounting across all adapters |
| Cleanup 3: tool trust boundaries | Fixed endpoints and strict arguments on new interfaces; guidance cannot grant execution; existing Factory gates retained | Full review of the product's broader pre-existing tool surface and tenant authorization |
| Dependency/platform priority | Patched CodeQL action pinned; [actual CI/container evidence](PLATFORM_EVIDENCE.md) recorded | Pillow upstream patch; SDK/CUDA migration remains deferred as requested |

The comparison utility is the first step toward the policy-replay and specialist
workbench ideas. It does not retrain, rerun side-effecting tools, or replace the
current classifier. Factory worker reconstruction after a crash also remains
future work; queue admission and persistent run reports do not implement it.

## Start from what already ships

| Existing surface | Evidence | Proposed improvement |
| --- | --- | --- |
| Chat, query, split routing, CLI, HTTP/RPC tools, and many domain-specific tools | [README](../README.md), [main.py](../router/main.py), [capability manifests](../router/plugin_manifest.py) | Consistent discovery, typed contracts, and compatibility across clients |
| Repository planning, patch generation/application, TDD, verification, and write opt-in | [Coding assistant](CODING_ASSISTANT.md), [orchestrator](../router/orchestrator.py) | Scoped repository instructions, reliable tool-message transport, and shared run evidence |
| Factory task dependencies, protected acceptance gates, bounded repair, isolated worktrees, human decisions, artifacts, and visual run inspection | [Factory guide](SOFTWARE_FACTORY.md), [factory.py](../router/factory.py) | Durable worker recovery and more selective model/tool routing |
| Concurrent independent Factory projects and FIFO inference leases | Factory guide, [factory API](../router/factory_api.py) | Scheduling across interactive traffic and workers, fair quotas, cancellation, and recovery |
| DeBERTa, ONNX/custom classifiers, local Kev/System One, Kev.js browser preview, and classifier training | [Models guide](MODELS.md), [decision adapter](../router/decision_classifier.py), [trainer](../router/train_classifier.py) | Comparative evaluation, calibration, new extractor adapters, and gradual promotion |
| Persistent spend reservations, scoring, and Cost-of-Pass | [spend_guard.py](../router/spend_guard.py), [scorer.py](../router/scorer.py), [Cost-of-Pass](COST_OF_PASS.md) | One consistent accounting view across processes, modes, classifiers, tools, and retries |

A read-only inspection of the local 1.0.1 server found 289 OpenAPI paths and
300 HTTP operations. These include pages and administrative operations, so they
are **not** a count of model-callable tools. The current MCP facade lists five
named wrapper tools. Neither number describes the whole product's tooling.
Inventory existing capabilities by execution mode before proposing replacements.

Specific gaps verified in this baseline:

- `/v1/chat/completions` waits for pipeline completion before emitting one SSE
  content chunk. Its request model does not declare tool schemas or tool-call IDs.
  This is a limitation of that compatibility endpoint, not an absence of tools
  or orchestration elsewhere in muLLM.
- Factory decisions and run reports persist, but the documented worker must stay
  alive; restarting the server does not reconstruct a dead worker.
- The durable spend ledger already exists. Some scorer summaries remain in
  memory, so reconcile the views rather than replacing the ledger.
- `ARCHITECTURE.md` describes old models, cache thresholds, and timeouts.
  `module_catalog.py` still describes a separate Code package/extra, whereas the
  current coding guide correctly documents a bundled harness. Audit and align
  these descriptions with installable behavior.

## Principles and evidence

Keep the [agent rules](../AGENTS.md) and Factory contracts central: executable
checks judge correctness, protected tests cannot be weakened by repair, required
human decisions never become consent through timeout, local-only policy is
enforced, and paid work reserves budget before dispatch. Tests make no paid cloud
calls by default. Separate the router environment from GPU runners and model
training environments; use Podman where process/network isolation is needed.

NVIDIA's [position paper](https://arxiv.org/pdf/2506.02153) supports specialization
of repeated agent steps and heterogeneous models. Its conversion sequence moves
from responsibly collected traces through curation, task grouping, model
selection, specialization, and iteration. Apply that as a measured development
method, not as proof that any particular small model will meet our quality bar.
The [research overview](https://research.nvidia.com/labs/lpr/slm-agents/) also
distinguishes a model-directed agent from a controller coordinating model calls.
muLLM already has substantial controller-driven machinery to build on.

Use Cost-of-Pass as the main product measure: accepted outcomes, total spend,
wall time, retries, and escalations. Include failures and local resource use.
Measure complete workflows as well as individual classifications. Keep evaluation
sets separate by project/session and time to reduce leakage from near-duplicates.

## Model and provider refresh

First-party catalogs checked December 28, 2026; documentation availability does
not establish account access or successful live integration.

| Family | 1.1 target | Status in this branch |
| --- | --- | --- |
| OpenAI frontier | `gpt-6.3-astra` | Explicit choice with mocked Responses payload/accounting tests; existing working default preserved |
| OpenAI daily driver | `gpt-6.2-sol` | Explicit choice; no verified Sol 6.3 listing found in the reviewed catalog |
| Anthropic daily/frontier | `claude-sonnet-5-6`, `claude-opus-5-6` | Explicit choices with mocked Messages contracts; Opus retention requirements documented and shown in picker |
| Google frontier | `gemini-4-carbon` | Replaces retired Argon in the default, short alias, and Chat picker |
| Google alternative | `gemini-4-neon` | Added to catalog and Chat picker, with explicit tier override supported |
| Lower-cost models | Keep supported Luna/Haiku/Flash-Lite choices; evaluate newer offerings | Do not upgrade every request to a frontier model |

Sources: [Astra](https://developers.openai.com/api/docs/models/gpt-6.3-astra),
[Sol](https://developers.openai.com/api/docs/models/gpt-6.2-sol),
[Claude lineup](https://platform.claude.com/docs/en/models/overview), and
[Google lineup](https://aistudio.google.com/docs/models).
Google redirects Argon requests from existing projects to Carbon and rejects
Argon for new projects. The [migration guide](https://aistudio.google.com/docs/whats-new-gemini-4-carbon#migrate-from-gemini-4-argon)
preserves request shape and standard prices. [Neon](https://aistudio.google.com/docs/models/gemini-4-neon)
is an additional option. The implemented change preserves historical Argon
accounting and explicit saved settings; migration instructions are in MODELS.md.

Replace fragile model-name conditionals with reviewed capability records:
supported endpoints, tools, structured output, modalities, reasoning controls,
context/output limits, prices and effective dates, retirement state, and
verification date. Preserve explicit operator model choices while clearly
reporting retired aliases. Fail clearly on unsupported requested features.
Do not silently strip tools or retry a side effect on another provider.

Model qualification must cover normal completion, streaming, tool messages,
structured outputs, cancellation, usage accounting, rate limits, and configured
privacy constraints. Keep long-running provider features behind a job interface;
do not enlarge the synchronous request deadline or spend allowance implicitly.

For additional services, first qualify the existing generic/gateway paths against
[Fireworks](https://docs.fireworks.ai/tools-sdks/openai-compatibility),
[Together](https://docs.together.ai/docs/inference/openai-compatibility), and
[Groq](https://console.groq.com/docs/openai). Their documented compatibility makes
them useful candidates, not interchangeable implementations. Add dedicated code
only for a demonstrated capability gap. Cerebras and several other providers
already have integrations; benchmark them before adding another vendor name.

## The three most useful upgrades

1. **Reliable access to existing tools and modes.** Consolidate existing manifests
   into a versioned capability catalog: schema, effects, permissions, cost class,
   availability, and supported execution modes. Retrieve a small relevant subset
   from the large tool collection instead of sending every schema on every turn.
   Improve the current compatibility adapters with real incremental streaming,
   preserved tool-call IDs/results, cancellation, and explicit capability errors.
   Keep chat, orchestrate, and Factory as deliberate user choices.
   **Acceptance:** named SDK/harness contract tests, multi-turn tool round trips,
   partial-stream failure tests, no unauthorized effects, and cancellation reaching
   the underlying worker/provider. Preserve existing tool and mode behavior.

2. **Measured small-model routing.** Extend the existing classifier interface with
   task-specific results: intent, complexity, freshness, required capabilities,
   candidate tool IDs, confidence, and abstention. Benchmark current rules and
   DeBERTa against local Kev, GLiNER-family extraction/classification, and a small
   Qwen specialist. Keep exact arithmetic, parsing, validation, and permission
   checks deterministic; replace semantic keyword guesses where measured models
   perform better. **Acceptance:** held-out task success and Cost-of-Pass improve
   without worse critical misroutes; publish coverage, error by class, calibration,
   p50/p95 latency, cold-start time, and RAM/VRAM. Begin in shadow mode with a
   bounded resource budget and explicit fallback.

3. **Recoverable, bounded Factory and orchestrator work.** Build recovery on the
   existing task graph, reports, leases, human decisions, and spend ledger.
   Persist worker ownership and checkpoints, reconcile interrupted calls, make
   safe steps idempotent, and provide fair queues for interactive and batch work.
   An interrupted non-idempotent remote operation needs reconciliation rather
   than a blind retry. **Acceptance:** kill/restart workers at representative
   checkpoints; preserve pending decisions, charges, artifacts, and protected
   files; avoid duplicate writes; demonstrate bounded queues at 1, 10, and 100
   synthetic sessions. This is a test matrix, not a throughput promise.

## Small-model candidates and promotion

| Candidate | Role to evaluate | Important boundary |
| --- | --- | --- |
| Existing DeBERTa/ONNX | Routing baseline and cheap CPU classification | Retain until a candidate wins on the same held-out tasks |
| Local [Kev](https://github.com/jaredpalmer/kev) / [System One](https://docs.typesafe.ai/api/system-one) | Multiple bounded decisions per input | Existing local integration; hosted Jev needs pre-call reservations and data policy |
| [GLiNER2](https://github.com/fastino-ai/GLiNER2) | Entities, routing labels, structured task fields | Original GLiNER is primarily NER; newer family APIs add classification/extraction. Benchmark exact checkpoint/version |
| [Qwen2.5-0.5B-Instruct](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct) / [Qwen3-0.6B](https://huggingface.co/Qwen/Qwen3-0.6B) | Small generative specialists and schema-constrained transformations | Comparison candidates, not an assumption that the smallest model is sufficient |
| Existing [Kev.js](https://github.com/ai-ecoverse/kev.js) preview | Browser-local classification experiments | Keep browser predictions separate from server authorization and spending |

Do not chain every model on every request. Select an adapter or conditional
cascade by task and resource budget. A classifier's score is not automatically a
calibrated probability, and detecting an entity or URL does not authorize its use.
Downloads remain explicit, checkpoint revisions and licenses are recorded, and
untrusted model repository code is not executed. A failed model load must retain
a usable lightweight installation.

## The three standout additions

1. **Compare routing policies on a recorded run.** Extend the existing Factory
   evidence and Cost-of-Pass views with controlled replay: which decisions would
   change, what errors appear, and what cost/latency is actually measured. Replay
   recorded tool outputs by default; never repeat writes or purchases merely to
   compare models. Mark estimated costs separately from observed results.
2. **Train a specialist from accepted work.** Extend the current trainer and
   classifier UI into a curated workflow: collect consented/redacted examples,
   review labels, train locally, compare with a held-out baseline, shadow the
   candidate, and promote or roll back explicitly. Keep outcome labels independent
   of the generating model and protect cross-user/private data.
3. **Let browser agents use the muLLM interface through WebMCP.** Add an educational
   page and a small opt-in bridge over existing actions: discover capabilities,
   inspect a Factory run, and preview a routing decision locally. Subsequent
   mutating actions reuse current authorization and human-decision controls.
   Ship one useful, tested example before expanding across the tool catalog.

These are staged extensions, not three new orchestration systems. The minimum
1.1 scope should include the WebMCP explainer and a bounded demonstration; broad
automatic specialization and policy replay can expand after the core gates pass.

## WebMCP, MCP, skills, plugins, and repository instructions

**Add a WebMCP learning page: yes. Add an optional adapter: yes. Make it a core
runtime requirement: no.** WebMCP exposes browser-page functionality; it does not
replace the existing server-side MCP/RPC surface. Qualify the actual supported
MCP version and transports against the [protocol specification](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports)
instead of inferring interoperability from similarly named HTTP routes.

The browser API is changing quickly. [Chrome's December update](https://developer.chrome.com/docs/ai/webmcp/updates)
documents `document.modelContext`; the [December 24 community draft](https://webmachinelearning.github.io/webmcp/)
already describes `window.toolManager` and `ToolSource`. That draft is not a W3C
Standard. Isolate version-specific bindings, identify tested browser builds,
feature-detect, and preserve ordinary UI behavior when unsupported. Teach the
distinction rather than publishing a supposedly universal snippet.

Use one capability policy underneath the adapters. Browser hints and model
classifications do not confer authority. Validate inputs and effects at execution,
reuse authenticated same-origin routes, bound results, enforce cancellation,
and keep untrusted tool output separate from instructions. Expose reviewed
operations individually rather than arbitrary URLs or commands.

Adopt [Agent Skills](https://agentskills.io/specification) format for portable
procedural guidance: discover metadata, load relevant SKILL.md content on demand,
and resolve bundled references within their package. A skill's declared tools do
not grant host permissions. Plugins bundle executable integrations/dependencies;
the current local Python plugin mechanism remains explicitly trusted local code,
not a safe installer for arbitrary downloaded plugins.

Implement scoped [AGENTS.md](https://agents.md/) loading for target repositories:
root-to-target directory scope, documented precedence, source paths/hashes in run
evidence, bounded context, and tests for nested files and path traversal. Preserve
user instructions and operator policy above repository guidance. Retrieved web
content cannot become repository instructions or expand permissions.

For unavoidable external retrieval, validate destination policy and DNS/IP
classes at connection time, control redirects, bound time/bytes/content types,
and prevent credentials crossing origins. Prefer fixed service endpoints and
resource IDs. Test these rules as executable boundaries; no classifier can make
arbitrary user-generated content intrinsically trusted.

## Three cleanup priorities

1. **Reconcile contracts, accounting, and documentation.** Consolidate duplicated
   provider request paths and catalog definitions behind tested adapters. Align
   module manifests, README, AGENTS, architecture, and known-bug lists with current
   behavior. Preserve old command/config compatibility with clear migrations.
2. **Record platform evidence before dependency and GPU migration.** SDK/ML/CUDA
   migration is deferred at the operator's request. Preserve actual CI, container
   and supplied Mac/Windows results in [PLATFORM_EVIDENCE.md](PLATFORM_EVIDENCE.md).
   Future compatibility work needs Python/OS/wheel/GPU/driver measurements.
3. **Make the tool trust boundary consistent.** Review the existing broad tool
   surface by effect and exposure. Share schema validation, filesystem/network
   policy, credentials, spend reservation, and audit events across modes. A Git
   worktree protects source separation; it is not a process sandbox.

## Dependency and CUDA work queue

PR #20 is already closed without merging. Preserve its useful suggestions as
separate migrations: coordinated OpenTelemetry updates; OpenAI/Anthropic/Google
SDK compatibility; ordinary runtime/tooling updates; and optional ML/GPU changes.
Do not copy its broad upper-bound changes without exercising the affected paths.
The baseline test run also surfaced a Starlette TestClient/httpx deprecation;
evaluate that with the web/test dependency family rather than suppressing it.

The stale CodeQL proposal in PR #9 is closed without merging, superseded by
[development PR #24](https://github.com/mybrainrunslinux/mullm/pull/24) with verified
v4.39.7 full-commit pins in both SARIF upload steps. Keep security fixes separate, retain the minor/patch
groups, and leave Dependabot security extras disabled as requested. Issue #22 and
the January 3 Pillow reminder remain the current advisory follow-up.

The `cuda128` extra and Windows launcher currently both pin torch 2.7.0. A generic
PyPI torch bump cannot establish compatibility with the selected CUDA index.
Resolve actual wheels for each supported Python/platform and test installation,
import, GPU execution, and classifier loading on representative hardware.
[PyTorch's version matrix](https://pytorch.org/get-started/previous-versions/)
documents different CUDA builds by release; newer documentation alone is not
proof that every wheel exists for every supported Python version.
[NVIDIA's compatibility table](https://docs.nvidia.com/deploy/cuda-compatibility/latest/minor-version-compatibility.html)
gives CUDA 13.x a driver-family minimum of 580, with feature/platform caveats.
Do not interpret the maximum CUDA version shown by a driver as an installed
toolkit or proof of application compatibility. Preserve older-GPU/CPU options and
keep external inference engines in separate environments.

## Delivery order and release gates

1. **Baseline and model maintenance:** this proposal, the verified Argon migration,
   then the requested Astra/Sol/Claude refresh with request/accounting tests.
   Keep this work independent of classifier experiments.
2. **Dependency qualification and capability inventory:** bounded dependency PRs,
   shared capability metadata over existing tools, corrected docs, and compatibility
   tests for the highest-value clients/modes.
3. **Small-model shadow evaluation:** add candidate adapters and a reproducible
   evaluation report; promote only demonstrated improvements.
4. **Recovery and traffic controls:** durable workers, accounting reconciliation,
   queue fairness, bounded cancellation, and fault-injection tests.
5. **Visible release demonstration:** WebMCP learning page and opt-in browser
   bridge; extend existing evidence views. The [Game Factory roadmap](GAME_FACTORY_ROADMAP.md)
   remains a parallel application track, not proof of general enterprise software
   reliability or a prerequisite for every router improvement.

Release gates: core wheel smoke tests; supported-Python/platform checks; separate
optional GPU profile evidence; no unexpected paid calls; no budget bypass in
concurrent/retried work; tool and client contract tests; held-out routing results;
restart/cancel tests; reviewed migration notes; and current dependency audits.
Resolve the tracked Pillow advisory when a patched upstream release is available.
Do not relabel unresolved findings as passing.

Initial baseline validation: 60 passed, 1 skipped across Factory, Factory API,
spend guards, frontier models, decision/external classifiers, and local plugins.
The optional real DeBERTa-load test was skipped in the model-free environment;
this is not classifier quality or GPU-performance evidence. One forced-local
planning query reported $0.00. No paid cloud evaluations or model training ran.

The Carbon/Neon change passed 53 focused tests covering frontier payloads and
pricing, provider selection, cloud strategy, spend guards, and release policy.
Critical Ruff checks and diff whitespace checks passed. Provider transports in
these tests are mocked; the change has not been live-qualified against Google.

The first implemented development batch passed **524 tests, with 5 optional
model/database checks skipped**, across the CI selection and route/browser-contract
checks. This includes 14 mocked WebMCP Node contracts and 10 mocked dictation-handler
cases. Critical Ruff checks, Python compilation and the configured high-severity
Bandit gate passed. A pre-existing Starlette TestClient/httpx deprecation warning
remains visible. No paid inference, model training/downloads, browser session or
GPU benchmark ran during implementation. These results are correctness evidence
for the tested paths, not live model quality or enterprise throughput evidence.
