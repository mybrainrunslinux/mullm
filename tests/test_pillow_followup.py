"""Delivery and release-check guards for the one-time GitHub reminder."""

import importlib.util
import json
from datetime import date
from pathlib import Path

import pytest
import requests

_SPEC = importlib.util.spec_from_file_location(
    "pillow_followup", Path(__file__).resolve().parents[1] / "scripts/pillow-followup.py"
)
followup = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(followup)


@pytest.fixture(autouse=True)
def reminder_repo(monkeypatch):
    monkeypatch.setenv("GITHUB_REPOSITORY", followup.REPOSITORY)


@pytest.mark.parametrize("today", [date(2027, 1, 2), date(2027, 1, 4), date(2028, 1, 3)])
def test_post_outside_review_date_never_uses_network(monkeypatch, today):
    monkeypatch.setattr(followup, "read_json", lambda *a, **kw: pytest.fail("Unexpected API call"))
    followup.run(post=True, today=today)


def test_closed_issue_stops_before_release_checks(monkeypatch):
    calls = []

    def read_json(endpoint, **kwargs):
        calls.append(endpoint)
        return {"state": "closed"}

    monkeypatch.setattr(followup, "read_json", read_json)
    followup.run(post=True, today=date(2027, 1, 3))
    assert calls == ["issue"]


def test_fork_cannot_post_to_upstream(monkeypatch):
    monkeypatch.setenv("GITHUB_REPOSITORY", "someone/fork")
    monkeypatch.setattr(followup, "read_json", lambda *a, **kw: pytest.fail("Unexpected API call"))
    with pytest.raises(RuntimeError, match="only for"):
        followup.run(post=True, today=date(2027, 1, 3))


def test_duplicate_marker_checks_later_pages_and_ignores_untrusted_author(monkeypatch):
    untrusted = {"body": followup.MARKER, "user": {"login": "someone"}}
    trusted = {"body": followup.MARKER, "user": {"login": "github-actions[bot]"}}
    calls = []

    def read_json(endpoint, *, params):
        calls.append((endpoint, params))
        return [untrusted] * 100 if params["page"] == 1 else [trusted]

    monkeypatch.setattr(followup, "read_json", read_json)
    assert followup.already_reminded()
    assert len(calls) == 2


def test_preview_does_not_write_and_successful_post_is_not_repeated(monkeypatch, capsys):
    comments = []
    writes = []

    def read_json(endpoint, *, params=None, body=None):
        if body is not None:
            assert endpoint == "comments"
            writes.append(body)
            comments.append({"body": body["body"], "user": {"login": "github-actions[bot]"}})
            return {"html_url": "https://github.com/mybrainrunslinux/mullm/issues/22#issuecomment-1"}
        if endpoint == "comments":
            return comments
        if endpoint == "search":
            return {"items": [{
                "number": 23, "title": "Untrusted @mention ignored",
                "html_url": "https://untrusted.example/pr", "url": "file:///etc/passwd",
            }]}
        if endpoint == "pillow":
            return {"info": {"version": "13.1.0"}, "urls": [{
                "yanked": False, "url": "https://untrusted.example/wheel",
            }]}
        return {"state": "open"}

    monkeypatch.setattr(followup, "read_json", read_json)
    followup.run()
    assert not writes
    assert "Preview only" in capsys.readouterr().out
    followup.run(post=True, today=date(2027, 1, 3))
    followup.run(post=True, today=date(2027, 1, 3))
    assert len(writes) == 1
    body = writes[0]["body"]
    assert "@mybrainrunslinux" in body
    assert "Pillow 13.1.0 is published" in body
    assert "/pull/23" in body
    assert "Untrusted @mention" not in body
    assert "untrusted.example" not in body
    assert followup.MARKER in body


@pytest.mark.parametrize("version,yanked,available", [
    ("13.0.0", False, False),
    ("13.1.0rc1", False, False),
    ("13.1.0", True, False),
    ("13.1.0", False, True),
    ("13.1.1", False, True),
    ("13.1.0) @someone [link](file:///etc/passwd", False, False),
])
def test_only_published_stable_non_yanked_fix_is_reported(monkeypatch, version, yanked, available):
    monkeypatch.setattr(followup, "read_json", lambda *a, **kw: {
        "info": {"version": version}, "urls": [{"yanked": yanked}]
    })
    assert ("is published on PyPI" in followup.release_status()) is available


def test_lookup_failures_still_produce_actionable_reminder_text(monkeypatch):
    def unavailable(*args, **kwargs):
        raise requests.ConnectionError("temporarily unavailable")

    monkeypatch.setattr(followup, "read_json", unavailable)
    assert "check the release manually" in followup.release_status()
    assert "check open PRs manually" in followup.pull_request_status()


@pytest.fixture
def http_transport(monkeypatch):
    """Exercise real Requests preparation/redirect handling without network I/O."""
    calls = []
    reply = {"status": 200, "headers": {}, "body": {"ok": True}}

    def send(adapter, request, **kwargs):
        calls.append((request, kwargs))
        response = requests.Response()
        response.request = request
        response.url = request.url
        response.status_code = reply["status"]
        response.headers.update(reply["headers"])
        response._content = json.dumps(reply["body"]).encode()
        return response

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", send)
    monkeypatch.setenv("GH_TOKEN", "test-token")
    monkeypatch.setenv("HTTPS_PROXY", "http://untrusted.example:8080")
    monkeypatch.setattr(requests.sessions, "get_netrc_auth", lambda *a: pytest.fail("Used netrc"))
    return calls, reply


@pytest.mark.parametrize("endpoint", [
    "file:///etc/passwd", "http://127.0.0.1/", "https://169.254.169.254/",
    "https://api.github.com.evil.example/", "https://api.github.com@evil.example/",
    "//evil.example/path", "https://api.github.com/", "unknown",
])
def test_arbitrary_destinations_rejected_before_transport(http_transport, endpoint):
    calls, _ = http_transport
    with pytest.raises(KeyError):
        followup.read_json(endpoint)
    assert not calls


def test_only_fixed_endpoints_and_github_receives_token(http_transport):
    calls, _ = http_transport
    for endpoint in ("issue", "comments", "search", "pillow"):
        assert followup.read_json(endpoint) == {"ok": True}
    assert [request.url for request, _ in calls] == [
        "https://api.github.com/repos/mybrainrunslinux/mullm/issues/22",
        "https://api.github.com/repos/mybrainrunslinux/mullm/issues/22/comments",
        "https://api.github.com/search/issues",
        "https://pypi.org/pypi/Pillow/json",
    ]
    for request, options in calls:
        assert request.method == "GET"
        assert options["verify"] is True
        assert not options["proxies"]
        assert options["timeout"] == (10, 30)
    assert all(r.headers["Authorization"] == "Bearer test-token" for r, _ in calls[:3])
    assert "Authorization" not in calls[-1][0].headers


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
@pytest.mark.parametrize("post", [False, True])
def test_redirects_never_forward_get_or_post(http_transport, status, post):
    calls, reply = http_transport
    reply.update(status=status, headers={"Location": "https://untrusted.example/steal"})
    with pytest.raises(requests.HTTPError, match="Unexpected redirect"):
        followup.read_json("comments", body={"body": "reminder"} if post else None)
    assert len(calls) == 1
    assert calls[0][0].url == "https://api.github.com/repos/mybrainrunslinux/mullm/issues/22/comments"


@pytest.mark.parametrize("endpoint", ["issue", "search", "pillow"])
def test_writes_restricted_to_tracking_issue_comments(http_transport, endpoint):
    calls, _ = http_transport
    with pytest.raises(ValueError, match="Only the tracking issue"):
        followup.read_json(endpoint, body={"body": "reminder"})
    assert not calls


def test_comment_post_encodes_json_and_query_cannot_change_destination(http_transport):
    calls, _ = http_transport
    followup.read_json("comments", body={"body": "A reminder"})
    followup.read_json("search", params={"q": "//evil.example/?next=file:///etc/passwd"})
    assert calls[0][0].method == "POST"
    assert json.loads(calls[0][0].body) == {"body": "A reminder"}
    assert calls[1][0].url.startswith("https://api.github.com/search/issues?q=")


def test_http_error_is_not_treated_as_success(http_transport):
    _, reply = http_transport
    reply["status"] = 403
    with pytest.raises(requests.HTTPError):
        followup.read_json("comments", body={"body": "reminder"})
