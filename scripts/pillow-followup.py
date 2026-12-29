#!/usr/bin/env python3
"""Send one GitHub issue reminder for the published Pillow security advisory.

The default mode previews the reminder without writing to GitHub. --post is
limited to the review window, and a marker prevents duplicate notifications.
"""

import argparse
import json
import os
import re
from datetime import date, datetime, timezone
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

REPOSITORY = "mybrainrunslinux/mullm"
ISSUE_NUMBER = 22
OWNER = "mybrainrunslinux"
REVIEW_START = date(2027, 1, 2)
REVIEW_END = date(2027, 1, 9)
MARKER = "<!-- mullm-pillow-CVE-2026-137940-followup-2027-01 -->"


def read_json(url, *, headers=None, data=None):
    request = Request(url, headers=headers or {}, data=data)
    with urlopen(request, timeout=30) as response:  # nosec B310
        return json.load(response)


def github(path, *, body=None):
    token = os.environ.get("GH_TOKEN")
    if not token:
        raise RuntimeError("GH_TOKEN is required for the GitHub reminder")
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": "2022-11-28",
        "Content-Type": "application/json",
    }
    data = json.dumps(body).encode() if body is not None else None
    return read_json(f"https://api.github.com/{path}", headers=headers, data=data)


def already_reminded():
    page = 1
    while True:
        comments = github(
            f"repos/{REPOSITORY}/issues/{ISSUE_NUMBER}/comments?per_page=100&page={page}"
        )
        if any(
            MARKER in comment["body"]
            and comment["user"]["login"] in {"github-actions[bot]", OWNER}
            for comment in comments
        ):
            return True
        if len(comments) < 100:
            return False
        page += 1


def release_status():
    try:
        release = read_json("https://pypi.org/pypi/Pillow/json")
        version = release["info"]["version"]
        match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", version)
        if not match:
            return "PyPI did not report a stable release version; check it manually."
        published = any(not item.get("yanked", False) for item in release["urls"])
        if tuple(map(int, match.groups())) >= (13, 1, 0) and published:
            return (
                f"[Pillow {version} is published on PyPI]"
                f"(https://pypi.org/project/Pillow/{version}/). "
                "Verify the advisory fix and supported wheels before updating."
            )
        return (
            f"PyPI currently reports Pillow {version}; a non-yanked stable release "
            "at or above 13.1.0 has not been confirmed. Record a new review date "
            "in this issue if the release is delayed."
        )
    except (URLError, ValueError, KeyError, TypeError):
        return "The automated PyPI check failed; please check the release manually."


def pull_request_status():
    query = urlencode({"q": f"repo:{REPOSITORY} is:pr is:open pillow", "per_page": 10})
    try:
        matches = github(f"search/issues?{query}")["items"]
        if not matches:
            return "No open PR mentioning Pillow was found. Check before creating one."
        links = [
            f"[#{int(item['number'])}](https://github.com/{REPOSITORY}/pull/{int(item['number'])})"
            for item in matches
        ]
        return "Open PRs mentioning Pillow (review their actual diffs): " + ", ".join(links)
    except (URLError, ValueError, KeyError, TypeError):
        return "The automated PR search failed; please check open PRs manually."


def run(*, post=False, today=None):
    today = today or datetime.now(timezone.utc).date()
    if os.environ.get("GITHUB_REPOSITORY", REPOSITORY) != REPOSITORY:
        raise RuntimeError("This reminder is only for mybrainrunslinux/mullm")
    if post and not REVIEW_START <= today <= REVIEW_END:
        print("Outside the January 2–9, 2027 reminder window; nothing posted.")
        return
    issue = github(f"repos/{REPOSITORY}/issues/{ISSUE_NUMBER}")
    if issue["state"] != "open":
        print("The tracking issue is closed; nothing posted.")
        return
    if already_reminded():
        print("The reminder was already posted; nothing posted.")
        return
    body = "\n\n".join([
        MARKER,
        f"@{OWNER} — scheduled follow-up for the Pillow security update in #{ISSUE_NUMBER}.",
        release_status(),
        pull_request_status(),
        "Check whether an existing dependency PR addresses CVE-2026-137940. "
        "Once a patched release is available, update the Pillow floors in "
        "`constraints.txt` and `pyproject.toml`, run both dependency audits and "
        "release checks, and close this issue after the merged security run passes.",
        "Dependabot security-update features remain disabled. This reminder does "
        "not install packages, merge PRs, or change audit findings.",
        "[Upstream advisory](https://github.com/python-pillow/Pillow/security/advisories/GHSA-rr9w-vmjp-9cg9)"
        f" · [Security scans](https://github.com/{REPOSITORY}/actions/workflows/security.yml)",
    ])
    if post:
        comment = github(
            f"repos/{REPOSITORY}/issues/{ISSUE_NUMBER}/comments", body={"body": body}
        )
        print(f"Reminder posted: {comment['html_url']}")
    else:
        print("Preview only; nothing posted.\n\n" + body)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--post", action="store_true", help="Post within the review window")
    run(post=parser.parse_args().post)
