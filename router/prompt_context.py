"""Exact request sizing for immutable instructions and optional source excerpts."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass

from router.repo_guidance import GuidanceError

QUERY_CHAR_LIMIT = 32_768


@dataclass(frozen=True)
class BoundedPrompt:
    content: str
    excerpts: dict[str, str]


def bounded_prompt(
    render: Callable[[dict[str, str]], str],
    sources: Mapping[str, str],
    *,
    reserved_chars: int = 0,
    require_complete: bool = False,
    label: str = "Task",
) -> BoundedPrompt:
    """Fit serialized framing, then share remaining space across source prefixes.

    ``render`` must retain mandatory text and label shortened source excerpts.
    ``reserved_chars`` accounts for an immutable prefix added at the dispatch
    boundary. Generated components must use ``require_complete=True``: they are
    never shortened to manufacture an apparently complete integration result.
    """
    empty = {name: "" for name in sources}
    baseline = render(empty)
    if len(baseline) + reserved_chars > QUERY_CHAR_LIMIT:
        raise GuidanceError(
            f"{label}: mandatory instructions and context framing exceed the "
            "32768-character query limit. Shorten the task or selected skills; "
            "repository guidance was not truncated."
        )
    full = dict(sources)
    complete = render(full)
    if len(complete) + reserved_chars <= QUERY_CHAR_LIMIT:
        return BoundedPrompt(complete, full)
    if require_complete:
        raise GuidanceError(
            f"{label}: complete generated content does not fit the 32768-character "
            "query limit with its instructions. Split the build into smaller units; "
            "no component was truncated or integrated."
        )

    # A common cap is fair to multiple files; short files leave room for longer
    # ones. Measure the actual serializer, including escaping and size labels.
    low, high = 0, min(max((len(value) for value in sources.values()), default=0),
                       QUERY_CHAR_LIMIT - reserved_chars)
    best = BoundedPrompt(baseline, empty)
    while low <= high:
        cap = (low + high) // 2
        excerpts = {name: value[:cap] for name, value in sources.items()}
        rendered = render(excerpts)
        if len(rendered) + reserved_chars <= QUERY_CHAR_LIMIT:
            best = BoundedPrompt(rendered, excerpts)
            low = cap + 1
        else:
            high = cap - 1
    return best
