"""Prompt budgets preserve instructions and never truncate integration artifacts."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from router.factory import FactorySpec, Gate, build_factory_prompt, run_factory
from router.orchestrator import Orchestrator, Plan, Task
from router.prompt_context import QUERY_CHAR_LIMIT, bounded_prompt
from router.repo_guidance import GuidanceError, RepositoryGuidance


@pytest.fixture
def guided_project(tmp_path):
    # Exercise the actual repository guidance that exposed this regression,
    # rather than a small stand-in that would leave ample unused request space.
    repository = Path(__file__).resolve().parents[1]
    guidance = (repository / "AGENTS.md").read_text()
    assert len(guidance) > 10_000
    (tmp_path / "AGENTS.md").write_text(guidance)
    (tmp_path / "main_context.py").write_text((repository / "router" / "main.py").read_text() + "\nSOURCE_TAIL\n")
    (tmp_path / "app.py").write_text("value = 'existing writable source'\n# WRITABLE_TAIL_SENTINEL\n")
    (tmp_path / "acceptance.py").write_text("PROTECTED_ACCEPTANCE_MARKER = True\n")
    return tmp_path, guidance


def contract(root, instruction="Implement the requested feature"):
    path = root / "factory.toml"
    path.write_text(f'''name = "context-test"
goals = ["Preserve existing behavior"]
tasks = [{json.dumps(instruction)}]
writable_files = ["app.py"]
context_files = ["main_context.py"]
protected_files = ["acceptance.py"]
artifacts = ["app.py"]
[[gates]]
name = "acceptance"
command = ["python", "acceptance.py"]
''')
    return path


def unexpected(*args, **kwargs):
    pytest.fail("Preflight/dry-run must not make network requests or create a worktree")


def test_exact_serializer_budget_handles_escaping_and_shares_source_space():
    sources = {"short": "small file", "first": '\\"\n' * 15_000, "second": "text " * 10_000}
    mandatory = "mandatory instruction " * 700
    fitted = bounded_prompt(lambda excerpts: json.dumps({"mandatory": mandatory, "files": excerpts}), sources)
    assert len(fitted.content) <= QUERY_CHAR_LIMIT
    parsed = json.loads(fitted.content)
    assert parsed["mandatory"] == mandatory
    assert parsed["files"]["short"] == sources["short"]
    assert 0 < len(parsed["files"]["first"]) == len(parsed["files"]["second"])
    assert sources["first"].startswith(parsed["files"]["first"])


def test_factory_with_actual_guidance_and_large_source_keeps_contract_intact(guided_project):
    root, text = guided_project
    spec = FactorySpec(name="test", goals=["Works"], tasks=["Implement the requested feature"],
                       writable_files=["app.py"], context_files=["main_context.py"], protected_files=["acceptance.py"],
                       artifacts=["app.py"], gates=[Gate(name="acceptance", command=["python", "acceptance.py"])])
    task = spec.ordered_tasks()[0]
    guidance = RepositoryGuidance(root).load(task.writable_files)
    built = build_factory_prompt(spec, task, root, guidance)
    assert len(built.content) <= QUERY_CHAR_LIMIT
    data = json.loads(built.content)
    assert data["repository_guidance"]["documents"][0]["content"] == text
    assert 0 < len(data["files"]["main_context.py"]) < 20_000
    assert data["file_context"]["main_context.py"]["complete"] is False
    assert data["file_context"]["main_context.py"]["writable"] is False
    assert data["files"]["app.py"] == (root / "app.py").read_text()
    assert "WRITABLE_TAIL_SENTINEL" in data["files"]["app.py"]
    assert data["file_context"]["app.py"]["complete"] is True
    assert data["file_context"]["app.py"]["total_chars"] == len((root / "app.py").read_text())
    assert data["output_contract"] == {"files": {"app.py": "COMPLETE FILE CONTENT"}}
    assert data["writable_files"] == ["app.py"]
    assert "PROTECTED_ACCEPTANCE_MARKER" not in built.content
    assert "acceptance.py" not in data["files"]


async def test_factory_dry_run_sizes_real_sources_without_mutation(guided_project, monkeypatch):
    root, _ = guided_project
    path = contract(root)
    before = {entry.relative_to(root): entry.read_bytes() for entry in root.rglob("*") if entry.is_file()}
    monkeypatch.setattr("router.factory._git", unexpected)
    monkeypatch.setattr("router.factory.httpx.AsyncClient", unexpected)
    result = await run_factory(path, root, "http://unused", dry_run=True)
    assert result["status"] == "planned"
    assert 0 < result["prompt_chars"]["task-1"] <= QUERY_CHAR_LIMIT
    after = {entry.relative_to(root): entry.read_bytes() for entry in root.rglob("*") if entry.is_file()}
    assert after == before


@pytest.mark.parametrize("dry_run", [True, False])
async def test_factory_mandatory_overflow_precedes_worktree_or_network(guided_project, monkeypatch, dry_run):
    root, _ = guided_project
    path = contract(root, instruction="Implement " + "required requirement " * 1800)
    monkeypatch.setattr("router.factory._git", unexpected)
    monkeypatch.setattr("router.factory.httpx.AsyncClient", unexpected)
    before = sorted(root.parent.iterdir())
    with pytest.raises(GuidanceError, match="mandatory.*32768"):
        await run_factory(path, root, "http://unused", dry_run=dry_run)
    assert sorted(root.parent.iterdir()) == before
    assert not (root / ".git").exists()


@pytest.mark.parametrize("dry_run", [True, False])
async def test_large_writable_file_is_never_excerpted_or_replaced(guided_project, monkeypatch, dry_run):
    root, _ = guided_project
    original = (root / "main_context.py").read_text()
    (root / "app.py").write_text(original)
    path = contract(root)
    monkeypatch.setattr("router.factory._git", unexpected)
    monkeypatch.setattr("router.factory.httpx.AsyncClient", unexpected)
    with pytest.raises(GuidanceError, match="writable files must fit in full.*patch-based orchestrator"):
        await run_factory(path, root, "http://unused", dry_run=dry_run)
    assert (root / "app.py").read_text() == original
    assert not (root / ".git").exists()


@pytest.mark.parametrize("content, message", [(b"\xff\xfe\x00binary", "valid UTF-8"),
                                             (b"valid-ascii\x00binary", "NUL byte")])
async def test_factory_binary_writable_source_fails_without_replacement(guided_project, monkeypatch, content, message):
    root, _ = guided_project
    (root / "app.py").write_bytes(content)
    path = contract(root)
    monkeypatch.setattr("router.factory._git", unexpected)
    monkeypatch.setattr("router.factory.httpx.AsyncClient", unexpected)
    with pytest.raises(GuidanceError, match=message):
        await run_factory(path, root, "http://unused", dry_run=True)
    assert (root / "app.py").read_bytes() == content


async def test_orchestrator_budgets_actual_guidance_around_source(guided_project, monkeypatch):
    root, text = guided_project
    posts = []
    monkeypatch.setattr("httpx.get", lambda *args, **kwargs: None)

    def post(url, json, **kwargs):
        posts.append(json)
        return SimpleNamespace(status_code=200, json=lambda: {
            "response": "FILE: app.py\nOLD:\nold_line\nNEW:\nnew_line\n", "cost": 0,
        })

    monkeypatch.setattr("httpx.post", post)
    orchestrator = Orchestrator(repo_root=str(root))
    await orchestrator.execute(Plan([Task(id=0, description="Implement the feature", target_files=["main_context.py"])]),
                               code_mode=True, apply=False)
    # The existing harness retries a non-applied local patch once. Both calls
    # remain mocked and must respect the same source/guidance budget.
    assert posts
    for request in posts:
        assert len(request["content"]) <= QUERY_CHAR_LIMIT
        prefix = request["content"].split("\n\nTask and harness requirements", 1)[0]
        assert json.loads(prefix)["documents"][0]["content"] == text
        assert "TRUNCATED excerpt" in request["content"]
        assert "SOURCE_TAIL" not in request["content"]


@pytest.mark.parametrize("dry_run", [True, False])
async def test_orchestrator_onefile_mandatory_overflow_fails_before_probes(guided_project, monkeypatch, dry_run):
    root, _ = guided_project
    monkeypatch.setattr("httpx.get", unexpected)
    monkeypatch.setattr("httpx.post", unexpected)
    tasks = [Task(id=index, description="Implement " + "requirement " * 350) for index in range(6)]
    with pytest.raises(GuidanceError, match="32768"):
        await Orchestrator(repo_root=str(root)).execute(
            Plan(tasks), dry_run=dry_run, onefile=True, target_file="game.html", code_mode=True)
    assert all(task.status == "pending" for task in tasks)
    assert not (root / "game.html").exists()


async def test_orchestrator_dry_run_with_large_existing_source_is_read_only(guided_project, monkeypatch):
    root, _ = guided_project
    before = (root / "main_context.py").read_bytes()
    monkeypatch.setattr("httpx.get", unexpected)
    monkeypatch.setattr("httpx.post", unexpected)
    result = await Orchestrator(repo_root=str(root)).execute(
        Plan([Task(id=0, description="Implement a feature", target_files=["main_context.py"])]),
        dry_run=True, code_mode=True, apply=True)
    assert result[0]["dry_run"] is True
    assert (root / "main_context.py").read_bytes() == before


async def test_minidag_refuses_oversized_complete_components_before_merge(guided_project, monkeypatch):
    root, _ = guided_project
    posts = []
    monkeypatch.setattr("httpx.get", lambda *args, **kwargs: None)

    def post(url, json, **kwargs):
        posts.append(json)
        assert not json["session_id"].endswith("-merge")
        return SimpleNamespace(status_code=200, json=lambda: {"response": "COMPLETE_COMPONENT " * 650, "cost": 0})

    monkeypatch.setattr("httpx.post", post)
    tasks = [Task(id=index, description=f"Implement feature {index}") for index in range(6)]
    with pytest.raises(GuidanceError, match="complete generated content.*32768"):
        await Orchestrator(repo_root=str(root)).execute(
            Plan(tasks), onefile=True, code_mode=True, apply=True, target_file="game.html")
    assert len(posts) == 2
    assert not (root / "game.html").exists()


def test_single_file_synthesis_sends_complete_sources_beyond_old_8k_cap(guided_project, monkeypatch):
    root, _ = guided_project
    content = "const value = 1;\n" * 550 + "COMPONENT_TAIL_SENTINEL"
    assert len(content) > 8000
    (root / "component.js").write_text(content)
    posts = []

    def post(url, json, **kwargs):
        posts.append(json)
        assert content in json["content"]
        assert len(json["content"]) <= QUERY_CHAR_LIMIT
        return SimpleNamespace(status_code=200, json=lambda: {"response": "<html>complete</html>"})

    monkeypatch.setattr("httpx.post", post)
    result = Orchestrator(repo_root=str(root))._synthesize_to_single_file(
        [{"patched_files": ["component.js"]}], str(root / "game.html"), "http://unused")
    assert result is True
    assert len(posts) == 1
    assert (root / "component.js").read_text() == content


def test_oversized_synthesis_preserves_existing_artifacts_without_request(guided_project, monkeypatch):
    root, _ = guided_project
    component = "complete generated component\n" * 2000
    (root / "component.js").write_text(component)
    (root / "game.html").write_text("<html>previous artifact</html>")
    monkeypatch.setattr("httpx.post", unexpected)
    with pytest.raises(GuidanceError, match="complete generated content"):
        Orchestrator(repo_root=str(root))._synthesize_to_single_file(
            [{"patched_files": ["component.js"]}], str(root / "game.html"), "http://unused")
    assert (root / "game.html").read_text() == "<html>previous artifact</html>"
    assert (root / "component.js").read_text() == component


def test_synthesis_does_not_silently_skip_missing_generated_components(guided_project, monkeypatch):
    root, _ = guided_project
    (root / "game.html").write_text("<html>previous artifact</html>")
    monkeypatch.setattr("httpx.post", unexpected)
    with pytest.raises(GuidanceError, match="Cannot integrate complete generated file"):
        Orchestrator(repo_root=str(root))._synthesize_to_single_file(
            [{"patched_files": ["missing.js"]}], str(root / "game.html"), "http://unused")
    assert (root / "game.html").read_text() == "<html>previous artifact</html>"


@pytest.mark.parametrize("content", [b"\xff\xfe binary", b"ascii\x00binary"])
def test_synthesis_rejects_binary_components_without_rewriting(guided_project, monkeypatch, content):
    root, _ = guided_project
    (root / "component.js").write_bytes(content)
    (root / "game.html").write_text("<html>previous artifact</html>")
    monkeypatch.setattr("httpx.post", unexpected)
    with pytest.raises(GuidanceError, match="Cannot integrate"):
        Orchestrator(repo_root=str(root))._synthesize_to_single_file(
            [{"patched_files": ["component.js"]}], str(root / "game.html"), "http://unused")
    assert (root / "component.js").read_bytes() == content
    assert (root / "game.html").read_text() == "<html>previous artifact</html>"
