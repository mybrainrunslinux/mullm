# Repository instructions and Agent Skills

muLLM's existing orchestrator and Software Factory load `AGENTS.md` for declared
target files. They can also load explicitly selected local Agent Skills. Both are
read-only model context: they do not add tools or change execution permissions.

## Scoped repository guidance

For a target such as `src/payments/service.py`, muLLM loads the following files if
present, in order:

```text
AGENTS.md
src/AGENTS.md
src/payments/AGENTS.md
```

The nearest file takes precedence for its directory and descendants, following
the [AGENTS.md convention](https://agents.md/). Instructions in unrelated sibling
directories are excluded. Multiple targets receive the union of their ancestor
instructions, with each document's scope attached. With no target, only the
repository root applies. Targets must be file paths relative to the repository
root; files may be new and need not exist yet.

Operator policy, the user's request, writable-file limits, output requirements,
acceptance gates and spending controls take precedence over repository guidance.
Selected skills cannot override applicable `AGENTS.md`. A document asking for a
new permission does not grant it. In particular, Factory's existing protected
acceptance files and local-only inference checks remain enforced in code.

Each source records its relative path, kind, directory scope, SHA-256 and byte
count. Dry-run output and Factory reports include this provenance without copying
instruction bodies into the report. The orchestrator also includes provenance
in successful task results. Factory prompt evidence contains the loaded text.

Guidance for declared task scopes is snapshotted before execution. A generated
change to a loaded document cannot replace that document's instructions during
the same run. The orchestrator preserves instructions in retry, TDD and synthesis
requests rather than truncating them to the legacy 1,500-character project summary.
Existing `CLAUDE.md`, `MULLM.md` and other legacy summaries still work separately.

Prompt construction measures the exact serialized request against the existing
32,768-character content limit. Factory preflights known tasks before creating
a worktree or contacting the server, including in dry-run. Guidance, task
requirements and existing writable-file contents remain complete. Only read-only
context can become a labeled excerpt. If a writable file cannot fit, use smaller
files or patch-based orchestration; Factory must not replace an unseen file tail.
Orchestrator integration also requires complete generated components rather than
clipping them to a fixed size. Later feedback or generated content may exceed
the limit after work has begun; each request is checked again and oversized
integration is refused. This does not predict future model output size or undo
already completed component work.

## Discover and select local skills

Create a package in `.agents/skills/<name>/SKILL.md` or
`.mullm/skills/<name>/SKILL.md`:

```markdown
---
name: local-review
description: Review a requested change using local executable checks.
---
Read the relevant code and acceptance requirements. Identify a focused local
check, inspect its result, and report remaining limitations honestly.
```

This uses the [Agent Skills format](https://agentskills.io/specification).
Names must match their directory, contain lowercase ASCII letters, digits and
single hyphens, and fit in 64 characters. Descriptions contain 1–1,024 characters.
The reader supports plain strings, JSON-compatible double-quoted strings,
single-quoted strings, and `|`, `|-`, `>`, `>-` block descriptions. It deliberately
does not implement general YAML, anchors, aliases or executable constructors.
Other metadata, including `allowed-tools`, remains inert text.

```bash
# Metadata only; no inference and no skill bodies in the output.
mullm --list-skills

# Explicit selection; repeat --skill to select another package.
mullm --orchestrate "Review src/service.py" --skill local-review --dry-run
mullm --orchestrate "Fix src/service.py" --skill local-review --code
```

Factory selects skills in the committed TOML contract:

```toml
skills = ["local-review"]
```

Only selected `SKILL.md` files enter prompts. Discovery returns name, description,
source path and hash. It does not activate skills or inject their bodies. A
duplicate name across the two roots is an error. A malformed discovered package
produces a diagnostic; an unrelated unselected package does not block explicit
selection of a valid skill.

Skill references, scripts, assets, remote URLs and installers are not followed or
executed. Referenced files need a separate, explicit workflow. This initial
support does not provide automatic skill selection or a general skill runtime.
muLLM's existing Python plugins remain a separate trusted-code integration.

## Limits and trust boundary

Instruction files must be regular UTF-8 files without NUL bytes. The loader
rejects symlinks in source paths and target ancestors, absolute paths, drive
paths, parent traversal and `.git` paths. On POSIX it opens each directory without
following symlinks. The portable fallback checks file identity and path components;
Windows behavior still needs native platform validation.

The limits are 16 KiB per file, 24 KiB of source text per task, and 64 entries
across skill discovery roots. Oversized instructions fail clearly instead of
silently dropping rules. The 32,768-character query limit also applies after
serialization and task context are combined. The orchestrator reduces its
already-truncated source-file excerpt to reserve space for guidance; oversized
task descriptions or combined Factory context require narrower inputs.

These checks constrain loading; they are not an operating-system sandbox or a
proof against prompt injection. Scope follows declared target files, not files a
model might mention later. Review repository instructions before using them, and
retain explicit write boundaries and executable acceptance checks. Factory offers
those boundaries; its worktree still is not a process sandbox.

Validation uses mocked HTTP and CPU-only filesystem tests for nested scopes,
traversal, symlinks, binary/special files, size limits, metadata, explicit skill
selection and both harnesses. It does not establish new Mac or Windows runtime
support claims.
