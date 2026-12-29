# Platform and dependency evidence for 1.1

Reviewed December 28, 2026 (America/Los_Angeles; runs completed December 29 UTC).
This is an evidence ledger, not a new platform certification or GPU benchmark.
No SDK, CUDA, driver, or model-weight migration is included in this development
batch. Existing installations and operator-selected models are preserved.

## Recorded runs

| Evidence | Commit | Observed result | What it establishes |
| --- | --- | --- | --- |
| [Platform Smoke](https://github.com/mybrainrunslinux/mullm/actions/runs/52437916753) | `7fc0586b3df193d07341736612d16488d5e6d77c` | Ubuntu, macOS and Windows Python 3.12 passed | Constrained editable install, compile, CLI help, storage/classifier-LUT/coverage/sandbox-policy unit smoke |
| [Release Dry Run](https://github.com/mybrainrunslinux/mullm/actions/runs/52437916646) | `7fc0586b3df193d07341736612d16488d5e6d77c` | 14 of 15 OS/Python wheel jobs passed; macOS 3.12 cancelled. Packaging and installed-server jobs passed | Wheel installation across the completed matrix; the overall run is not green and the cancelled cell supplies no pass evidence |
| [Podman smoke](https://github.com/mybrainrunslinux/mullm/actions/runs/49516672656) | `91f51187f8ab1462fa54e1b6b7165593db512870` | Passed | Earlier Linux container build, health request and deterministic zero-cost query; not validation of current branch |
| [Security](https://github.com/mybrainrunslinux/mullm/actions/runs/52437916628) | `7fc0586b3df193d07341736612d16488d5e6d77c` | Bandit passed; pip-audit failed; Semgrep and Grype passed | Known Pillow audit finding remains visible; no claim of a clean audit |

The release matrix covers Python 3.11–3.15 on Ubuntu, macOS and Windows.
Hosted `*-latest` runner labels are mutable. Consult each job's setup log for
the exact OS image and architecture; do not infer Apple Silicon, Windows GPU,
CUDA, Metal, audio-device, or browser compatibility from these labels.

The first [1.1 platform run](https://github.com/mybrainrunslinux/mullm/actions/runs/52444646277)
at `5f6acb8` added guidance and queue checks. Windows reported 78 passed, 5 skipped,
and one failure: skill scope provenance used backslashes instead of the manifest's
portable forward-slash representation. Commit `5b8ee8c` fixes that serialization;
the next native run must verify it. This is a recorded development finding, not a
dependency/driver failure or a reason to remove the Windows check. Subsequent
run results are linked on [PR #24](https://github.com/mybrainrunslinux/mullm/pull/24).

The current Dockerfile builds a Python 3.12 slim image, runs as UID 1001, stores
state under `/data`, and configures a separate Ollama endpoint. The smoke script
disables cloud inference and forces its query to groundtruth. It does not load a
GPU model, test inference throughput, or certify NVIDIA driver compatibility.
Its build currently installs base dependencies without `constraints.txt`, so a
passing historical image is not a reproducible lockfile for a new build.

## Dependencies and security maintenance

- Keep the existing SDK and optional ML constraints during this batch. In
  particular, the `cuda128` extra currently specifies `torch==2.7.0`; that is an
  observed configuration, not a recommendation to combine newer torch wheels
  with the old index. Driver/runtime/wheel/model compatibility needs a separate
  measured matrix before changing it.
- Dependabot's broad dependency PR #20 was closed without merging. Its mixed
  SDK/ML updates are not evidence of compatible runtime upgrades. Minor/patch
  groups now separate runtime, tooling, OpenTelemetry and CUDA/ML; major updates
  and Pillow remain independently reviewable. No blanket audit exclusions were
  added and additional Dependabot features remain disabled.
- Replace the stale CodeQL #9 proposal with the verified
  [v4.39.7 security release](https://github.com/github/codeql-action/releases/tag/v4.39.7),
  pinned to `536ab0cf61cdc964bbc218ac93b5274e7c297b2c`. The repository uses
  `upload-sarif`, not the `init` path described in that release's token-exposure
  advisory. This update does not change installed application dependencies.
- Pillow remains tracked in [issue #22](https://github.com/mybrainrunslinux/mullm/issues/22).
  The existing one-time January 3 reminder and dependency update process remain
  in place. Do not ignore the advisory or distribute an unqualified private fork
  simply to make an audit green.

## Evidence still needed

For a useful Mac or Windows report, record OS version and architecture, Python
and muLLM version/commit, installation command and extras, backend/model, and
whether the workload used CPU, Metal or CUDA. Include one cold start, a normal
query, cancellation, two household sessions, voice playback/microphone behavior
if used, and relevant errors with prompts/keys redacted. Hardware/resource
measurements should state model quantization, context/output size and concurrent
load. A successful CLI import is a different result from a successful workload.

Before changing GPU dependencies, record driver, GPU architecture, runner,
torch build/runtime, available VRAM and the exact workload. Use isolated runner
environments and retain the previous configuration for rollback. Do not delete
model weights or other binaries as part of source cleanup.
