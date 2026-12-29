#!/usr/bin/env python3
"""Send one GitHub issue reminder for the published Pillow security advisory.

The default mode previews the reminder without writing to GitHub. --post is
limited to the review date, and a marker prevents duplicate notifications.
"""

import argparse
import os
import re
from datetime import date, datetime, timezone

import requests

REPOSITORY = "mybrainrunslinux/mullm"
ISSUE_NUMBER = 22
OWNER = "mybrainrunslinux"
REVIEW_DATE = date(2027, 1, 3)
MARKER = "<!-- mullm-pillow-CVE-2026-137940-followup-2027-01 -->"
# Callers select an operation, never a URL. Neither API response URLs nor user
# content can change the destination, repository, issue, or package.
ENDPOINTS = {
    "issue": f"https://api.github.com/repos/{REPOSITORY}/issues/{ISSUE_NUMBER}",
    "comments": f"https://api.github.com/repos/{REPOSITORY}/issues/{ISSUE_NUMBER}/comments",
    "search": "https://api.github.com/search/issues",
    "pillow": "https://pypi.org/pypi/Pillow/json",
}


def read_json(endpoint, *, params=None, body=None):
    url = ENDPOINTS[endpoint]
    if body is not None and endpoint != "comments":
        raise ValueError("Only the tracking issue's comments endpoint accepts writes")
    headers = {"Accept": "application/json"}
    if endpoint != "pillow":
        token = os.environ.get("GH_TOKEN")
        if not token:
            raise RuntimeError("GH_TOKEN is required for the GitHub reminder")
        headers.update({
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
        })
    with requests.Session() as session:
        # This GitHub-hosted job uses explicit authentication and direct HTTPS;
        # do not inherit proxy routing or credentials from .netrc/environment.
        session.trust_env = False
        with session.request(
            "POST" if body is not None else "GET", url,
            params=params, json=body, headers=headers,
            timeout=(10, 30), allow_redirects=False,
        ) as response:
            if 300 <= response.status_code < 400:
                raise requests.HTTPError("Unexpected redirect from a fixed API endpoint")
            response.raise_for_status()
            return response.json()


def already_reminded():
    page = 1
    while True:
        comments = read_json("comments", params={"per_page": 100, "page": page})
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
        release = read_json("pillow")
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
    except (requests.RequestException, ValueError, KeyError, TypeError):
        return "The automated PyPI check failed; please check the release manually."


def pull_request_status():
    try:
        matches = read_json("search", params={
            "q": f"repo:{REPOSITORY} is:pr is:open pillow", "per_page": 10,
        })["items"]
        if not matches:
            return "No open PR mentioning Pillow was found. Check before creating one."
        links = [
            f"[#{int(item['number'])}](https://github.com/{REPOSITORY}/pull/{int(item['number'])})"
            for item in matches
        ]
        return "Open PRs mentioning Pillow (review their actual diffs): " + ", ".join(links)
    except (requests.RequestException, ValueError, KeyError, TypeError):
        return "The automated PR search failed; please check open PRs manually."


def run(*, post=False, today=None):
    today = today or datetime.now(timezone.utc).date()
    if os.environ.get("GITHUB_REPOSITORY", REPOSITORY) != REPOSITORY:
        raise RuntimeError("This reminder is only for mybrainrunslinux/mullm")
    if post and today != REVIEW_DATE:
        print("Not January 3, 2027; nothing posted.")
        return
    issue = read_json("issue")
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
        "not upgrade Pillow, merge PRs, or change audit findings.",
        "[Upstream advisory](https://github.com/python-pillow/Pillow/security/advisories/GHSA-rr9w-vmjp-9cg9)"
        f" · [Security scans](https://github.com/{REPOSITORY}/actions/workflows/security.yml)",
    ])
    if post:
        read_json("comments", body={"body": body})
        print(f"Reminder posted: https://github.com/{REPOSITORY}/issues/{ISSUE_NUMBER}")
    else:
        print("Preview only; nothing posted.\n\n" + body)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--post", action="store_true", help="Post on January 3, 2027")
    run(post=parser.parse_args().post)
