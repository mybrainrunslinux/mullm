# Local inference admission

muLLM 1.1 adds a bounded queue shared by local text requests in **one server
process**, including interactive queries and Factory/orchestrator calls made
through that server. It acquires capacity before model selection or eviction and
holds it until generation or streaming ends. Groundtruth/cache hits do not wait
for a GPU slot. The existing Factory lease still coordinates its own workers.

The default allows one active local text generation, up to 32 waiting requests,
and up to four waiting requests per session. Session fairness gives the least
recently served eligible session its next turn, preserving order within each
session. An alternative FIFO policy serves the oldest eligible request. Neither
policy interrupts a generation already running.

Configure these environment variables **before starting the server**:

| Variable | Default | Purpose |
| --- | --- | --- |
| `MULLM_LOCAL_QUEUE_CONCURRENCY` | `1` | Active local text requests per process |
| `MULLM_LOCAL_QUEUE_MAX_PENDING` | `32` | Waiting requests; zero disables waiting |
| `MULLM_LOCAL_QUEUE_PER_SESSION` | `1` | Active requests allowed per session |
| `MULLM_LOCAL_QUEUE_MAX_PENDING_PER_SESSION` | `4` | Waiting requests per session |
| `MULLM_LOCAL_QUEUE_WAIT_SECONDS` | `10` | Maximum admission wait; limited to 25 seconds |
| `MULLM_LOCAL_QUEUE_POLICY` | `session_fair` | `session_fair` or `fifo` |

Keep concurrency at one on a shared household GPU until measurements show that
parallel generation improves useful throughput without memory pressure. Give
each household client a distinct stable `session_id`. Client-supplied sessions
are scheduling hints, **not authenticated user identities or tenant quotas**.
The outer `MULLM_MAX_CONCURRENT_QUERIES` limit also applies to `/query`; it can
reject requests before they enter this queue.

Queue waits consume the existing `/query` deadline; they do not enlarge it.
Full or expired admission returns HTTP 429 with `Retry-After: 1`. A local SSE
stream already has HTTP headers, so it reports an error event with
`code: "local_queue_busy"` and `retry_after: 1`, then `[DONE]`. Clients should
back off with jitter and a retry limit. Congestion never causes paid cloud
fallback, even when quality escalation is enabled.

`GET /api/queue` reports aggregate capacity, active/pending counts, oldest wait,
completed work, rejections and timeouts. It uses the server's normal access
controls and exposes no session IDs or prompts. Counters reset on restart.
Explicit stream cancellation and transport cancellation remove pending work and
close active upstream iterators. Closing the connection cannot guarantee a
separate model runner has stopped computation immediately.

## Tested scope and cluster roadmap

CPU-only tests exercise 1, 10 and 100 synthetic sessions, fairness, queue limits,
timeouts, cancellation and slot cleanup. They measure scheduling correctness;
they are not a GPU throughput benchmark or a claim of 100-user serving capacity.
Speech, image generation, direct external runner calls and training do not yet
share this resource queue. Multiple uvicorn workers each own independent queues.
Use one server process when depending on this admission limit.

Before multi-server or thousand-user deployment, add authenticated tenant
quotas, a shared durable broker/lease service with fencing, per-runner VRAM and
model affinity, interactive/batch reservations, deadline propagation, overload
metrics and worker crash tests. Interrupted side effects require reconciliation,
not blind replay. These remain separate work from household admission control.
