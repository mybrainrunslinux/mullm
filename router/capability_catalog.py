"""Versioned, read-only discovery over the existing capability-group registry.

This is neither an execution registry nor an authorization engine. All routing
uses existing IDs; filtering is exact and deterministic, with no model calls.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from typing import Any

from router.plugin_manifest import capability_manifests

SCHEMA_VERSION = 1

EXECUTION_MODES = {
    "query": {
        "label": "Chat and routed queries",
        "entry_points": ["mullm QUESTION", "POST /query", "POST /v1/chat/completions", "/chat"],
        "limitations": [
            "Backend/model availability and configured local/cloud policy determine execution.",
            "The OpenAI compatibility endpoint does not yet implement tool-message round trips or incremental provider streaming.",
        ],
    },
    "orchestrate": {
        "label": "Repository orchestration",
        "entry_points": ["mullm --orchestrate TASK_OR_FILE", "router.orchestrator.Orchestrator"],
        "limitations": [
            "CLI/programmatic workflow; this catalog does not provide a remote orchestration executor.",
            "Patch application is explicit; CLI writes require --apply and --self-update.",
        ],
    },
    "factory": {
        "label": "Software Factory",
        "entry_points": ["mullm --factory SPEC", "mullm --factory-batch WORKSPACE", "/factory"],
        "limitations": [
            "The CLI worker executes the acceptance contract; the Factory page observes runs and handles decisions.",
            "Run reports persist, but restarting the server does not reconstruct a dead worker.",
            "Current Factory model requests force local inference and disable cloud escalation.",
        ],
    },
    "research": {
        "label": "Research and benchmarks",
        "entry_points": ["mullm --bench", "/research", "/bench"],
        "limitations": [
            "CLI --bench reads archived results by default; live CLI benchmarks require explicit spend opt-in.",
            "Dataset, backend, and optional dependency availability vary by benchmark.",
        ],
    },
    "studio": {
        "label": "Media and Studio workflows",
        "entry_points": ["/studio", "/image", "/video", "/3d", "/tts"],
        "limitations": [
            "Individual capabilities may need local tools, GPU backends, downloads, or provider credentials.",
            "A listed page or capability does not prove that its backend is installed or healthy.",
        ],
    },
}

TRANSPORTS = {
    "http": {
        "label": "HTTP API", "discovery": "/openapi.json",
        "limitations": ["OpenAPI includes administrative and page operations; its route count is not a callable-tool count."],
    },
    "cli": {
        "label": "CLI", "discovery": "mullm --help",
        "limitations": ["Commands run with the invoking user's local permissions and explicit workflow options."],
    },
    "browser_ui": {
        "label": "Browser interface", "discovery": "/urls",
        "limitations": ["A UI page is not automatically a model-callable tool."],
    },
    "mcp_http": {
        "label": "HTTP MCP-style facade", "discovery": "/mcp/tools",
        "limitations": [
            "Currently advertises five named wrapper tools; this does not count the product's broader capabilities.",
            "The current HTTP facade does not establish full MCP transport or stdio compatibility.",
        ],
    },
    "json_rpc": {
        "label": "JSON-RPC", "discovery": "/rpc",
        "limitations": ["Only methods implemented by the JSON-RPC dispatcher are callable; group membership adds no methods."],
    },
    "webmcp": {
        "label": "Experimental browser WebMCP", "discovery": "/webmcp",
        "limitations": [
            "Off by default; three reviewed capability/run-summary reads, not arbitrary capability execution.",
            "Requires an appropriate browser API and page opt-in; browser adapters currently have mocked contract tests only.",
        ],
    },
}


@dataclass(frozen=True)
class DiscoveryNotes:
    modes: tuple[str, ...] = ()
    transports: tuple[str, ...] = ("http", "browser_ui")
    tags: tuple[str, ...] = ()
    potential_effects: tuple[str, ...] = ("unspecified",)
    limitations: tuple[str, ...] = ()


_NOTES = {
    "chat": DiscoveryNotes(
        modes=("query",), transports=("http", "cli", "browser_ui", "mcp_http", "json_rpc"),
        tags=("routing", "classification", "split"),
        potential_effects=("inference", "network_outbound", "cloud_cost", "cache_write", "telemetry_write"),
    ),
    "research": DiscoveryNotes(
        modes=("research",), transports=("http", "cli", "browser_ui"), tags=("benchmark",),
        potential_effects=("local_files", "inference", "network_outbound", "cloud_cost"),
    ),
    "code": DiscoveryNotes(
        modes=("orchestrate", "factory"), transports=("http", "cli", "browser_ui", "webmcp"),
        tags=("repository", "patches"),
        potential_effects=("local_files", "subprocess", "inference", "network_outbound", "cloud_cost"),
        limitations=(
            "CLI runs the coding workflows; listed HTTP APIs and pages expose particular operations and run state.",
            "WebMCP exposes only Factory summaries, never patch application, worker launch, or approval.",
        ),
    ),
    "api": DiscoveryNotes(
        modes=("query", "orchestrate", "factory"),
        transports=("http", "browser_ui", "mcp_http", "json_rpc", "webmcp"),
        tags=("discovery", "routing"), potential_effects=("mixed_read_write", "network_outbound", "cloud_cost"),
        limitations=("Protocol facades expose different subsets; read their individual discovery contracts.",),
    ),
    "image": DiscoveryNotes(
        modes=("studio",), potential_effects=("local_files", "gpu", "network_outbound", "cloud_cost"),
    ),
    "video": DiscoveryNotes(
        modes=("studio",), potential_effects=("local_files", "gpu", "network_outbound", "cloud_cost"),
    ),
    "3d": DiscoveryNotes(
        modes=("studio",), potential_effects=("local_files", "gpu", "network_outbound", "cloud_cost"),
    ),
    "knowledge": DiscoveryNotes(
        modes=("research",), tags=("joplin", "obsidian"),
        potential_effects=("local_files", "network_outbound"),
        limitations=("Knowledge integration requires its configured store; listing it does not connect to that store.",),
    ),
}


def _filter_text(value: str | None, field: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > 64:
        raise ValueError(f"{field} must be a string of at most 64 characters")
    return value.strip().casefold() or None


def capability_catalog(
    *, group: str | None = None, capability: str | None = None,
    mode: str | None = None, transport: str | None = None,
    tags: list[str] | tuple[str, ...] = (), limit: int = 100,
) -> dict[str, Any]:
    """Return additive discovery metadata; exact filters combine with AND.

    Modes/transports describe relevant entry points, not the Cartesian product
    of executable operations. Unknown groups, IDs, and tags select no records;
    invalid mode/transport names fail rather than suggesting unsupported access.
    """
    group = _filter_text(group, "group")
    capability = _filter_text(capability, "capability")
    mode = _filter_text(mode, "mode")
    transport = _filter_text(transport, "transport")
    if mode is not None and mode not in EXECUTION_MODES:
        raise ValueError(f"Unknown mode: {mode}")
    if transport is not None and transport not in TRANSPORTS:
        raise ValueError(f"Unknown transport: {transport}")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise ValueError("limit must be an integer from 1 to 100")
    if not isinstance(tags, (list, tuple)) or len(tags) > 8:
        raise ValueError("tags must be a list of at most eight strings")
    normalized_tags = []
    for tag in tags:
        normalized = _filter_text(tag, "tag")
        if normalized is None:
            raise ValueError("tags must not be blank")
        if normalized not in normalized_tags:
            normalized_tags.append(normalized)

    matches = []
    for base in capability_manifests():
        notes = _NOTES.get(base["id"], DiscoveryNotes(transports=()))
        record_tags = sorted({base["id"].casefold(), base["group"].casefold(), *notes.tags, *notes.modes})
        if group and base["group"].casefold() != group:
            continue
        if capability and capability not in (base["id"].casefold(), base["label"].casefold()):
            continue
        if mode and mode not in notes.modes:
            continue
        if transport and transport not in notes.transports:
            continue
        if any(tag not in record_tags for tag in normalized_tags):
            continue
        matches.append({
            **base,
            "execution_modes": list(notes.modes),
            "transports": list(notes.transports),
            "tags": record_tags,
            "potential_effects": list(notes.potential_effects),
            "limitations": list(notes.limitations),
        })

    return {
        "schema_version": SCHEMA_VERSION,
        "scope": "capability_groups",
        "metadata_enforces_permissions": False,
        "limitations": [
            "This catalog groups existing capabilities; it is not a complete tool registry or live health check.",
            "Permissions and potential effects describe capabilities; actual authorization and execution gates remain in their handlers.",
            "Mode and transport membership identifies relevant surfaces, not every possible operation across those surfaces.",
            "Module installation state and browser tool opt-in are separate from capability discovery.",
        ],
        "execution_modes": deepcopy(EXECUTION_MODES),
        "transports": deepcopy(TRANSPORTS),
        "filters": {"group": group, "capability": capability, "mode": mode,
                    "transport": transport, "tags": normalized_tags, "limit": limit},
        "matched": len(matches),
        "returned": min(len(matches), limit),
        "truncated": len(matches) > limit,
        "plugins": matches[:limit],
    }
