# Security Policy

The README security badge links to this policy and the tracked findings below.
It is not a claim that all scans pass or that every optional integration is free
of vulnerabilities. [Live security scan results](https://github.com/mybrainrunslinux/mullm/actions/workflows/security.yml)
remain available, and audit failures continue to fail CI.

## Current Dependency Follow-up

Reviewed December 28, 2026: the dependency audit reports **CVE-2026-137940** in
Pillow 13.0.0. Upstream has merged the fix for 13.1.0, with release planned for
January 2, 2027; the patched release is not yet available on PyPI at this review.

The affected ImageMath integer operations are not called by muLLM's shipped
image handlers. This finding is tracked as **awaiting upstream release**, not
patched or suppressed. The review does not cover arbitrary user code or optional
third-party integrations.

- [Tracking issue and owner](https://github.com/mybrainrunslinux/mullm/issues/22)
- [Published upstream advisory](https://github.com/python-pillow/Pillow/security/advisories/GHSA-rr9w-vmjp-9cg9)
- [Upstream release milestone](https://github.com/python-pillow/Pillow/milestone/67)
- Next review: **January 3, 2027**. The issue tracks the upgrade, validation, and
  confirmation that the merged security workflow passes.

The GitHub reminder workflow makes one scheduled check on January 3, 2027, around
09:17 America/Los_Angeles, and mentions the issue owner. There are no daily retries;
it skips a closed issue or an existing reminder, and a date guard prevents a
repeat in future years. GitHub email delivery follows the owner's notification
settings. Scheduled workflows only
become active after they are merged into the default branch. Retire this one-off
workflow when the follow-up is complete.

The reminder uses fixed GitHub and PyPI HTTPS endpoints, refuses redirects, and
sends its token only to GitHub. API response links and user content are never
used as network destinations. Its Requests dependency is installed separately
from the application, under the repository's security constraints.

For future findings, record the affected usage, owner, upstream fix status, and
next review date. An unresolved advisory must not be represented as a passing
scan. Any temporary exception needs a documented scope, expiration, and review;
there is no exception for this Pillow advisory.

## Reporting Vulnerabilities

**Do not open a public GitHub issue for security vulnerabilities.**

Email: security@mullm.com

Include:
- Description of the vulnerability
- Steps to reproduce
- Affected versions (check `GET /health` for current version)
- Potential impact

We aim to respond within 72 hours and provide a fix or mitigation plan within 14 days.

## Supported Versions

| Version | Supported |
|---------|-----------|
| 1.0.x | Supported at release; optional extras audited separately |
| Latest on `main` | Yes |
| < 1.0 | No |

muLLM 1.0.x and the latest `main` branch receive security fixes. Older pre-1.0 development
branches are not supported.

On 2026-11-05, a fresh core wheel installation without `constraints.txt` passed
pip-audit. This is a dated result, not a permanent zero-CVE guarantee. A separate
optional integration audit found four distinct unresolved advisories for
ChromaDB 1.5.9: PYSEC-2026-311, PYSEC-2026-3813, PYSEC-2026-3814, and
PYSEC-2026-3815 (the auditor reported five rows, including a duplicate).
ChromaDB stays opt-in; SQLite is the core default. The optional constraints file
cannot fix these unresolved advisories. Browser model assets and GPU/TTS extras
need their own audits and are not covered by the core result.

## Dependency Vulnerability Scanning

Dependencies and source are scanned using GitHub Actions:

- Bandit for high-severity Python security checks on `router/`
- pip-audit for pinned dependency constraints and resolved wheel-installed dependencies
- Semgrep OSS rules for Python, default security rules, and secrets
- Grype filesystem scan with a high-severity cutoff

### Run locally

```bash
python -m venv .security-venv
. .security-venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -c constraints.txt -e ".[security]"
python -m bandit -c pyproject.toml -r router -lll
python -m pip_audit -r constraints.txt --strict --desc
bash scripts/security-wheel-audit.sh
```

The CI workflow (`.github/workflows/security.yml`) runs on every push to `main`, pull requests to
`main`, and weekly. Grype fails builds on high or critical findings.

### Dependency Update Review

Dependabot's version-update groups contain only minor and patch updates. The
OpenTelemetry family, CUDA packages, optional ML integrations, and development
tools each have their own group; other runtime dependencies share a separate
group. Major upgrades remain individual PRs. Groups are review queues, not
automatic approval or a guarantee of compatibility.

Pillow is excluded only from the routine maintenance group so its tracked fix
can be reviewed independently. It is still eligible for version updates and
remains covered by both dependency audits.

CUDA updates must be checked against the CUDA 12.8 wheel index and kept consistent
with `packaging/windows/launcher.py`. The core test suite does not validate the
optional GPU/ML installation paths.

Security remediation is reviewed separately from routine maintenance. The group
rules explicitly apply only to version updates, and there are no blanket package
or version exclusions. Dependabot vulnerability alerts and automatic security
updates remain disabled by maintainer choice; GitHub Actions audits and tracked
follow-ups remain the active security process. Do not assume a version-update PR
will arrive for a security fix already allowed by a broad dependency range.

## Disclosure Policy

- We follow responsible disclosure.
- Reporters are credited in release notes unless they prefer anonymity.
- We do not pursue legal action against researchers acting in good faith.
