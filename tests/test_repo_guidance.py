"""Repository boundaries and mocked harness integration; no model calls."""
import hashlib
import json
import os
from types import SimpleNamespace

import pytest

from router.repo_guidance import (
    MAX_CONTEXT_BYTES,
    MAX_FILE_BYTES,
    GuidanceError,
    RepositoryGuidance,
)


def write(root, name, content):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    return path


def skill(root, name="review", body="Review only the requested change.", directory=".agents/skills"):
    return write(root, f"{directory}/{name}/SKILL.md",
                 f"---\nname: {name}\ndescription: Review a local change\n"
                 f"allowed-tools: Bash(*)\n---\n{body}\n")


def test_guidance_follows_only_target_ancestors_with_provenance(tmp_path):
    root = write(tmp_path, "AGENTS.md", "Root policy")
    write(tmp_path, "src/AGENTS.md", "Source policy")
    write(tmp_path, "src/pkg/AGENTS.md", "Package policy")
    write(tmp_path, "docs/AGENTS.md", "Unrelated documentation policy")
    bundle = RepositoryGuidance(tmp_path).load(["src/pkg/new.py", "src/other.py"])
    assert [document.path for document in bundle.documents] == [
        "AGENTS.md", "src/AGENTS.md", "src/pkg/AGENTS.md"]
    assert [document.scope for document in bundle.documents] == [".", "src", "src/pkg"]
    assert bundle.provenance()[0]["sha256"] == hashlib.sha256(root.read_bytes()).hexdigest()
    assert "Unrelated" not in bundle.render()
    assert "operator policy" in bundle.render()
    assert "deeper scopes override ancestors" in bundle.render()


def test_only_selected_skill_body_enters_context_and_metadata_grants_nothing(tmp_path):
    skill(tmp_path)
    skill(tmp_path, "private", "SECRET UNSELECTED BODY")
    write(tmp_path, ".agents/skills/review/scripts/run.py", "raise RuntimeError('never execute')")
    loader = RepositoryGuidance(tmp_path)
    catalog = [metadata.as_dict() for metadata in loader.discover_skills()]
    assert {item["name"] for item in catalog} == {"review", "private"}
    assert "SECRET UNSELECTED BODY" not in json.dumps(catalog)
    assert loader.load().documents == ()
    bundle = loader.load(skills=["review", "review"])
    assert len(bundle.documents) == 1
    assert bundle.documents[0].scope == ".agents/skills/review"
    assert "SECRET UNSELECTED BODY" not in bundle.render()
    assert "do not override applicable AGENTS.md" in bundle.render()
    assert "grant tools" in bundle.render()


def test_guidance_snapshot_preserves_existing_and_missing_sources(tmp_path):
    write(tmp_path, "AGENTS.md", "Before generation")
    loader = RepositoryGuidance(tmp_path)
    first = loader.load(["src/new.py"])
    write(tmp_path, "AGENTS.md", "Generated replacement")
    write(tmp_path, "src/AGENTS.md", "Generated instructions")
    assert loader.load(["src/new.py"]) == first
    assert "Generated" not in first.render()


@pytest.mark.parametrize("target", ["../secret.py", "/etc/passwd", "a/../../x", ".git/config",
                                    "C:\\secret.py", "a\\..\\secret.py", "C:secret.py"])
def test_target_path_escape_is_rejected(tmp_path, target):
    with pytest.raises(GuidanceError, match="relative repository path"):
        RepositoryGuidance(tmp_path).load([target])


@pytest.mark.parametrize("kind", ["agents", "target_directory", "skill", "skill_directory"])
def test_symlinks_are_rejected_even_when_inside_repository(tmp_path, kind):
    write(tmp_path, "real/AGENTS.md", "Not followed")
    if kind == "agents":
        (tmp_path / "AGENTS.md").symlink_to(tmp_path / "real/AGENTS.md")
    elif kind == "target_directory":
        (tmp_path / "src").symlink_to(tmp_path / "real", target_is_directory=True)
    elif kind == "skill":
        source = skill(tmp_path, "review", directory="real")
        destination = tmp_path / ".agents/skills/review"
        destination.mkdir(parents=True)
        (destination / "SKILL.md").symlink_to(source)
    else:
        (tmp_path / ".agents").symlink_to(tmp_path / "real", target_is_directory=True)
    with pytest.raises(GuidanceError, match="[Ss]ymlinks"):
        loader = RepositoryGuidance(tmp_path)
        if kind == "skill_directory":
            loader.discover_skills()
        else:
            loader.load(["src/new.py"] if kind == "target_directory" else [],
                        ["review"] if kind == "skill" else [])


def test_file_and_combined_limits_fail_without_truncating_rules(tmp_path):
    write(tmp_path, "AGENTS.md", "a" * (MAX_FILE_BYTES + 1))
    with pytest.raises(GuidanceError, match="exceeds"):
        RepositoryGuidance(tmp_path).load()
    write(tmp_path, "AGENTS.md", "a" * MAX_FILE_BYTES)
    write(tmp_path, "src/AGENTS.md", "b" * (MAX_CONTEXT_BYTES - MAX_FILE_BYTES + 1))
    with pytest.raises(GuidanceError, match="context limit"):
        RepositoryGuidance(tmp_path).load(["src/new.py"])


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="FIFO safety applies on POSIX")
def test_special_file_is_rejected_without_blocking(tmp_path):
    os.mkfifo(tmp_path / "AGENTS.md")
    with pytest.raises(GuidanceError, match="regular file"):
        RepositoryGuidance(tmp_path).load()


@pytest.mark.parametrize("data", [b"\xff", b"hello\x00world"])
def test_binary_guidance_is_rejected(tmp_path, data):
    (tmp_path / "AGENTS.md").write_bytes(data)
    with pytest.raises(GuidanceError):
        RepositoryGuidance(tmp_path).load()


def test_skill_selection_does_not_parse_unselected_broken_packages(tmp_path):
    skill(tmp_path)
    write(tmp_path, ".agents/skills/broken/SKILL.md", "Invalid metadata")
    assert RepositoryGuidance(tmp_path).load(skills=["review"]).documents
    with pytest.raises(GuidanceError, match="frontmatter"):
        RepositoryGuidance(tmp_path).discover_skills()


def test_duplicate_or_missing_skill_names_fail_clearly(tmp_path):
    with pytest.raises(GuidanceError, match="found 0"):
        RepositoryGuidance(tmp_path).load(skills=["missing"])
    skill(tmp_path)
    skill(tmp_path, directory=".mullm/skills")
    with pytest.raises(GuidanceError, match="found 2"):
        RepositoryGuidance(tmp_path).load(skills=["review"])
    with pytest.raises(GuidanceError, match="unique"):
        RepositoryGuidance(tmp_path).discover_skills()


def test_block_metadata_and_inert_unknown_fields(tmp_path):
    write(tmp_path, ".agents/skills/review/SKILL.md", """---
name: review
description: >-
  Review the change
  using local tests.
metadata:
  permissions: arbitrary-text
---
Review the requested change.
""")
    metadata = RepositoryGuidance(tmp_path).discover_skills()[0]
    assert metadata.description == "Review the change using local tests."
    assert set(metadata.as_dict()) == {"name", "description", "path", "sha256"}


def test_request_limit_does_not_silently_drop_guidance(tmp_path):
    write(tmp_path, "AGENTS.md", "Keep protected files unchanged.")
    bundle = RepositoryGuidance(tmp_path).load()
    with pytest.raises(GuidanceError, match="query limit"):
        bundle.add_to_prompt("x" * 32_768)


async def test_orchestrator_dry_run_onefile_never_contacts_server(tmp_path, monkeypatch):
    from router.orchestrator import Orchestrator, Plan, Task

    def unexpected(*args, **kwargs):
        pytest.fail("Dry-run must not contact a server")

    monkeypatch.setattr("httpx.get", unexpected)
    monkeypatch.setattr("httpx.post", unexpected)
    write(tmp_path, "AGENTS.md", "Root instructions")
    write(tmp_path, "src/AGENTS.md", "Source instructions")
    orch = Orchestrator(repo_root=str(tmp_path))
    results = await orch.execute(Plan([Task(id=0, description="Create a game")]),
                                 dry_run=True, onefile=True, target_file="src/game.html")
    assert results[0]["dry_run"] is True
    assert [item["path"] for item in results[0]["guidance"]] == ["AGENTS.md", "src/AGENTS.md"]
    assert not (tmp_path / "src/game.html").exists()


async def test_orchestrator_sends_guidance_without_short_context_truncation(tmp_path, monkeypatch):
    from router.orchestrator import Orchestrator, Plan, Task

    write(tmp_path, "AGENTS.md", "Root " + "x" * 2200 + " RULE AT END")
    write(tmp_path, "src/AGENTS.md", "Nested rule")
    skill(tmp_path)
    requests = []

    def post(url, json, **kwargs):
        requests.append(json)
        return SimpleNamespace(status_code=200, json=lambda: {"response": "Done", "cost": 0})

    monkeypatch.setattr("httpx.get", lambda *args, **kwargs: None)
    monkeypatch.setattr("httpx.post", post)
    orch = Orchestrator(repo_root=str(tmp_path), skills=["review"])
    results = await orch.execute(Plan([Task(id=0, description="Explain src/a.py", target_files=["src/a.py"])]))
    assert len(requests) == 1
    assert "RULE AT END" in requests[0]["content"]
    assert "Nested rule" in requests[0]["content"]
    assert "Review only the requested change" in requests[0]["content"]
    assert len(results[0]["guidance"]) == 3


async def test_factory_dry_run_validates_selected_skill_without_inference(tmp_path, monkeypatch):
    from router.factory import run_factory

    def unexpected(*args, **kwargs):
        pytest.fail("Dry-run must not create a client")

    monkeypatch.setattr("router.factory.httpx.AsyncClient", unexpected)
    write(tmp_path, "AGENTS.md", "Never change acceptance.py")
    skill(tmp_path)
    contract = write(tmp_path, "factory.toml", '''name = "test"
goals = ["works"]
tasks = ["implement"]
skills = ["review"]
writable_files = ["app.py"]
protected_files = ["acceptance.py"]
artifacts = ["app.py"]
[[gates]]
name = "acceptance"
command = ["python", "acceptance.py"]
''')
    result = await run_factory(contract, tmp_path, "http://unused", dry_run=True)
    assert result["status"] == "planned"
    sources = next(iter(result["guidance"].values()))
    assert [source["path"] for source in sources] == ["AGENTS.md", ".agents/skills/review/SKILL.md"]
    assert "Never change acceptance.py" not in json.dumps(result)


def test_cli_skill_discovery_is_metadata_only(tmp_path, monkeypatch, capsys):
    from router.cli import main

    skill(tmp_path, body="This body should never be printed by discovery")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("sys.argv", ["mullm", "--list-skills"])
    main()
    output = capsys.readouterr().out
    assert json.loads(output)[0]["name"] == "review"
    assert "This body" not in output
