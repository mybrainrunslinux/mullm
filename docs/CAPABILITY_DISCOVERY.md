# Capability discovery in muLLM 1.1

`GET /api/plugins` retains its existing `plugins` list and the original fields
from `router/plugin_manifest.py`. Additive version 1 metadata describes reviewed
workflow entry points, transports, potential effects, and limitations. Clients
should inspect `schema_version` and ignore unfamiliar additive fields.

This is a catalog of **capability groups**, not a newly invented exhaustive tool
registry. The product has a broad collection of tools and workflows. The current
HTTP MCP-style facade advertises five named wrappers, while OpenAPI includes UI,
administrative, and specialized endpoints. Those are different inventories and
their counts must not be used interchangeably.

## Ask for a smaller relevant subset

Filters are exact, case-insensitive matches against reviewed names and tags;
they do not call a model, infer intent, search the web, or probe a provider.
Different filters combine with AND. Every requested tag must match.

| Filter | Example | Meaning |
| --- | --- | --- |
| `group` | `studio` | Existing capability group |
| `capability` | `code` | Existing capability ID or full label |
| `mode` | `factory` | Relevant reviewed workflow |
| `transport` | `cli` | Relevant entry-point transport |
| `tag` | `repository` | One exact tag; repeat for additional required tags |
| `limit` | `10` | Return 1–100 groups; the default is 100 |

For example, `?mode=factory&transport=cli` selects the Code group, and
`?group=studio` selects the existing image, video, and 3D groups.
`?tag=repository&tag=factory` selects Code. Unknown capability IDs, groups, and
tags return an empty list. Invalid modes, transports, lengths, or limits fail
validation. `matched`, `returned`, and `truncated` distinguish a limited result
from the entire matched set; ordering follows the existing capability registry.

Python callers can use the same pure-data function:

```python
from router.capability_catalog import capability_catalog

catalog = capability_catalog(mode="factory", transport="cli", limit=10)
```

The HTTP `tag` query parameter maps to the function's `tags` list.

## Entry points have different contracts

The catalog describes query/chat, orchestrate, Factory, research, and Studio
workflows. These names are discovery categories, distinct from the UI's
configuration mode. Mode/transport membership indicates relevant surfaces; it
does not mean every operation in a group is callable through every listed
transport.

For example, Factory execution belongs to a CLI worker. `/factory` observes
durable reports and handles decisions. The optional WebMCP bridge only reads
small summaries. Listing Code under HTTP or WebMCP does not expose a remote
worker launcher, patch applier, or approval operation.

MCP clients should read `/mcp/tools` for actual callable schemas. HTTP clients
should read `/openapi.json` and the specific endpoint contracts. JSON-RPC
supports its implemented method set. A browser UI page is not automatically a
tool, and the current HTTP MCP-style facade is not a claim of full MCP protocol,
stdio, or arbitrary harness compatibility.

## Effects, installation, and authorization

`potential_effects` is conservative documentation for a group: workflows may
write local files, run subprocesses, use a GPU, contact a provider, or incur
cost. It is neither a per-operation effect guarantee nor a permission grant.
Existing permission categories remain intact. The envelope explicitly sets
`metadata_enforces_permissions` to false: authorization, spend checks, consent,
and validation still belong to execution handlers.

Discovery makes no live availability checks, reads no credential values, and
loads no inference backend. `status` labels come from the existing registry;
they do not establish installation, account access, or successful provider
qualification. New unannotated groups have unspecified effects and no assumed
workflow bindings until reviewed.

`GET /api/modules/manifest` describes installation/UI guidance separately.
Code is bundled in `mullm`, with no separate Code package or extra. The WebMCP
guide is also bundled; its `enabled` module field describes the guide's
availability, not browser tool registration. Registration remains off until
the user explicitly opts in on `/webmcp`. Environment flags reflected in module
metadata are not proof that an endpoint is blocked or a package was removed.

## Maintenance and verification

`router/capability_catalog.py` overlays small reviewed annotations on the existing
registry. Preserve base field compatibility when editing it. Update limitations
when an implementation actually changes, and test its entry points rather than
marking a planned feature supported. Avoid automatic execution or broad tool
promotion based on discovery tags.

`tests/test_capability_catalog.py` covers legacy field preservation, scope,
filter combinations, bounds, unknown inputs, deterministic ordering, isolation
between responses, credential-value exclusion, conservative future entries,
and bundled Code/WebMCP metadata. It uses CPU-only local fixtures and no model,
GPU, cloud API, or browser session.
