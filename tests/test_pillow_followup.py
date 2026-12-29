"""Delivery and release-check guards for the one-time GitHub reminder."""

import importlib.util
from datetime import date
from pathlib import Path
from urllib.error import URLError

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "pillow_followup", Path(__file__).resolve().parents[1] / "scripts/pillow-followup.py"
)
followup = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(followup)


@pytest.fixture(autouse=True)
def reminder_repo(monkeypatch):
    monkeypatch.setenv("GITHUB_REPOSITORY", followup.REPOSITORY)


@pytest.mark.parametrize("today", [date(2027, 1, 1), date(2027, 1, 10), date(2028, 1, 2)])
def test_post_outside_window_never_contacts_github(monkeypatch, today):
    monkeypatch.setattr(followup, "github", lambda *a, **kw: pytest.fail("Unexpected API call"))
    followup.run(post=True, today=today)


def test_closed_issue_stops_before_release_checks(monkeypatch):
    calls = []

    def github(path, **kwargs):
        calls.append(path)
        return {"state": "closed"}

    monkeypatch.setattr(followup, "github", github)
    monkeypatch.setattr(followup, "read_json", lambda *a, **kw: pytest.fail("Unexpected lookup"))
    followup.run(post=True, today=date(2027, 1, 2))
    assert calls == [f"repos/{followup.REPOSITORY}/issues/22"]


def test_fork_cannot_post_to_upstream(monkeypatch):
    monkeypatch.setenv("GITHUB_REPOSITORY", "someone/fork")
    monkeypatch.setattr(followup, "github", lambda *a, **kw: pytest.fail("Unexpected API call"))
    with pytest.raises(RuntimeError, match="only for"):
        followup.run(post=True, today=date(2027, 1, 2))


def test_duplicate_marker_checks_later_pages_and_ignores_untrusted_author(monkeypatch):
    untrusted = {"body": followup.MARKER, "user": {"login": "someone"}}
    trusted = {"body": followup.MARKER, "user": {"login": "github-actions[bot]"}}
    calls = []

    def github(path):
        calls.append(path)
        return [untrusted] * 100 if path.endswith("page=1") else [trusted]

    monkeypatch.setattr(followup, "github", github)
    assert followup.already_reminded()
    assert len(calls) == 2


def test_preview_does_not_write_and_successful_post_is_not_repeated(monkeypatch, capsys):
    comments = []
    writes = []

    def github(path, *, body=None):
        if body is not None:
            writes.append(body)
            comments.append({"body": body["body"], "user": {"login": "github-actions[bot]"}})
            return {"html_url": "https://github.com/mybrainrunslinux/mullm/issues/22#issuecomment-1"}
        if "comments?" in path:
            return comments
        if path.startswith("search/"):
            return {"items": [{"number": 23, "title": "Untrusted @mention ignored"}]}
        return {"state": "open"}

    monkeypatch.setattr(followup, "github", github)
    monkeypatch.setattr(followup, "read_json", lambda *a, **kw: {
        "info": {"version": "13.1.0"}, "urls": [{"yanked": False}]
    })
    followup.run()
    assert not writes
    assert "Preview only" in capsys.readouterr().out
    followup.run(post=True, today=date(2027, 1, 2))
    followup.run(post=True, today=date(2027, 1, 3))
    assert len(writes) == 1
    body = writes[0]["body"]
    assert "@mybrainrunslinux" in body
    assert "Pillow 13.1.0 is published" in body
    assert "/pull/23" in body
    assert "Untrusted @mention" not in body
    assert followup.MARKER in body


@pytest.mark.parametrize("version,yanked,available", [
    ("13.0.0", False, False),
    ("13.1.0rc1", False, False),
    ("13.1.0", True, False),
    ("13.1.0", False, True),
    ("13.1.1", False, True),
])
def test_only_published_stable_non_yanked_fix_is_reported(monkeypatch, version, yanked, available):
    monkeypatch.setattr(followup, "read_json", lambda *a, **kw: {
        "info": {"version": version}, "urls": [{"yanked": yanked}]
    })
    assert ("is published on PyPI" in followup.release_status()) is available


def test_lookup_failures_still_produce_actionable_reminder_text(monkeypatch):
    def unavailable(*args, **kwargs):
        raise URLError("temporarily unavailable")

    monkeypatch.setattr(followup, "read_json", unavailable)
    monkeypatch.setattr(followup, "github", unavailable)
    assert "check the release manually" in followup.release_status()
    assert "check open PRs manually" in followup.pull_request_status()
