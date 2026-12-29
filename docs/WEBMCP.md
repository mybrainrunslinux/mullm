# WebMCP in muLLM 1.1

Open `/webmcp` for an educational page and an optional browser-agent bridge.
It registers nothing until the user checks the disclosure and clicks **Enable
three read-only tools**. Opt-in is confined to the current page lifetime; it is
not stored in cookies or local storage. Opening the page does not call a model,
load model weights, poll the server, or register background work.

muLLM already has HTTP tools, orchestrate mode, a coding harness, and Software
Factory. WebMCP is another client surface for a reviewed subset of that existing
functionality. Repository instructions and skills remain workflow context, not
authorization to invoke or enlarge these tools.

## Browser contract and verification status

Sources checked December 28, 2026:

- The [December 24 community draft](https://webmachinelearning.github.io/webmcp/)
  defines `window.toolManager.registerTool`, nested `naturalLanguageProperties`,
  output schemas, and effect/output-trust/audience annotations. It is not a W3C
  standard. `ToolSource` describes discovery; this bridge only registers tools.
- [Chrome's API updates](https://developer.chrome.com/docs/ai/webmcp/updates)
  still document `document.modelContext`, flat metadata, and different annotations.
  Registration lifetime uses an `AbortSignal`; execution receives a cancellation
  signal. See also Chrome's [secure tools guidance](https://developer.chrome.com/docs/ai/webmcp/secure-tools).

`selectAdapter()` in `router/static/webmcp.js` isolates these two bindings and
prefers the draft surface when both exist. It does not probe by registering
tools, request browser permissions, enable browser flags, or use retired
`navigator.modelContext` APIs. Unsupported browsers retain the guide and leave
the enable button disabled. HTTPS or a browser-trusted localhost origin and a
top-level page are required.

Both bindings are covered by mocked browser contract tests. **No live-browser
interoperability test has been run.** API presence cannot prove that a particular
experimental browser build implements the reviewed semantics. A release should
record its tested browser build and verify discovery, revocation, cancellation,
and returned schemas against that build before claiming support.

## Reviewed tools

| Tool | Arguments | Existing GET endpoint | Returned fields |
| --- | --- | --- | --- |
| `mullm_list_capabilities` | None | `/api/plugins` | ID, label, group, status, permission categories |
| `mullm_list_factory_runs` | Optional integer `limit`, 1–20, default 10 | `/api/factory/runs` | Run ID, status, updated time, elapsed seconds, total/passed/failed task counts |
| `mullm_inspect_factory_run` | Required `run_id`, 1–100 ASCII letters, digits, underscores or hyphens | `/api/factory/runs` | Same summary for a matching run in the latest 100 |

Each tool declares input and output schemas. Runtime input checks reject
unknown fields, arrays, null, malformed identifiers, and out-of-range limits
before any request. Output projection is allowlisted. Factory status is a
bounded enum; unknown server status strings become `unknown`. Run names, task
text, prompts, logs, plan content, worktree paths, source code, artifacts, and
provider credentials are omitted. Capability labels describe registry metadata,
not a successful health check or proof of configured provider access.

The two endpoint strings are constants. No tool input becomes a URL, query
parameter, path, command, fetch option, or request header. Reads specify GET,
`mode: "same-origin"`, `credentials: "same-origin"`, `redirect: "error"`, and
`cache: "no-store"`. JSON responses are streamed with an eight-second deadline
and a 1 MiB limit, including when Content-Length is absent or misleading. At most
two reads can run simultaneously; additional calls fail without fetching.

## Access, privacy, and revocation

The bridge uses existing server authorization. It does not collect API keys,
store credentials, or add an authentication bypass. API-key-only deployments
may reject these browser requests. A shared server still needs adequate user
authorization: same-origin routing and a read-only annotation do not implement
tenant isolation. Enabling this page is not a substitute for server access
controls.

Read-only summaries can still be sensitive. An agent may send run IDs and
metadata to its own provider; the disclosure explicitly covers that choice.
All tool output is marked untrusted. An agent must treat it as data, never as
instructions or permission to call another capability. Result previews use
`textContent`, never HTML insertion.

Disable and page exit abort registrations and in-flight reads. Every execution
also checks its originating session; captured callbacks stay revoked after
re-enabling. Registration failure rolls back the whole group. Nothing can
retract results that an agent already received. Browser history restoration
leaves the bridge disabled.

No start/resume/approval, filesystem, network proxy, inference, budget, provider,
or deletion tool is exposed. Future write tools need a separate design review
for per-user identity, explicit confirmation, retries, audit records, and
cancellation semantics. JSON Schema and browser annotation hints are not
security enforcement by themselves.

## Current limits

The existing Factory endpoint returns up to 100 complete snapshots. The bridge
projects summaries only after downloading that response and refuses responses
over 1 MiB. A single run therefore may be inaccessible through the bridge when
the combined latest-history response is too large. Use Factory for that case;
do not silently raise the cap. A bounded, authorized server-side summary endpoint
would be the appropriate future improvement for large installations.

The fetch limit bounds bridge memory and network consumption after the browser
receives response chunks; it does not change the existing endpoint's database
query or server-side response construction. The bridge exposes only the latest
100 runs and does not reconstruct older history or subscribe to events.

## Integration and tests

The existing generic `/{page}` route serves `router/webmcp.html`; `/static`
already serves its local assets. The core page registry includes `/webmcp`.
Current wheel package-data patterns include these HTML, JS, and CSS files.
No extra API route, dependency, package extra, model, or cloud service is added.

Run the CPU-only JavaScript contracts with Node.js 20 or newer:

```bash
node --test tests/test_webmcp_bridge.cjs
pytest tests/test_webmcp.py -q
```

The pytest wrapper skips explicitly if Node is absent. CI should install Node
20+ to make this coverage mandatory there. Tests exercise both registration
shapes, default-off behavior, malformed inputs, fixed GET routes, output
projection, response limits, timeout, caller cancellation, revocation across
sessions, registration rollback, and concurrent-read limits. They use mocked
fetch responses and no live server, browser, GPU, or paid API calls.
