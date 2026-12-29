"""Discovery must remain accurate and side-effect-free without loading models."""

import json

import pytest

from router.capability_catalog import capability_catalog
from router.module_catalog import module_manifest
from router.plugin_manifest import capability_manifests


def test_catalog_preserves_existing_capability_records_and_defines_scope():
    payload = capability_catalog()
    assert payload["schema_version"] == 1
    assert payload["scope"] == "capability_groups"
    assert payload["metadata_enforces_permissions"] is False
    assert payload["returned"] == payload["matched"] == len(capability_manifests())
    assert payload["truncated"] is False
    current = {record["id"]: record for record in payload["plugins"]}
    for old in capability_manifests():
        assert {key: current[old["id"]][key] for key in old} == old
    assert "five named wrapper tools" in " ".join(payload["transports"]["mcp_http"]["limitations"])
    assert "not a callable-tool count" in " ".join(payload["transports"]["http"]["limitations"])


def test_mode_transport_and_tag_filters_select_a_relevant_subset():
    factory = capability_catalog(mode="factory")
    assert {record["id"] for record in factory["plugins"]} == {"code", "api"}
    assert [record["id"] for record in capability_catalog(mode="factory", transport="cli")["plugins"]] == ["code"]
    selected = capability_catalog(tags=["studio"], group="studio")
    assert {record["id"] for record in selected["plugins"]} == {"image", "video", "3d"}
    assert [record["id"] for record in capability_catalog(tags=["repository", "factory"])["plugins"]] == ["code"]
    assert capability_catalog(tags=["repository", "routing"])["plugins"] == []


def test_filters_use_exact_normalized_names_and_deterministic_limits():
    assert [record["id"] for record in capability_catalog(capability=" CHAT ")["plugins"]] == ["chat"]
    assert [record["id"] for record in capability_catalog(capability="API")["plugins"]] == ["api"]
    assert capability_catalog(capability="cha")["plugins"] == []
    assert capability_catalog(tags=["nonexistent"])["plugins"] == []
    assert capability_catalog(group="nonexistent")["plugins"] == []
    full = capability_catalog()
    limited = capability_catalog(limit=2)
    assert limited["plugins"] == full["plugins"][:2]
    assert limited["matched"] == full["matched"]
    assert limited["returned"] == 2
    assert limited["truncated"] is True
    assert capability_catalog(tags=["STUDIO", "studio"])["filters"]["tags"] == ["studio"]


@pytest.mark.parametrize("arguments", [
    {"mode": "nonexistent"}, {"transport": "stdio"}, {"limit": 0}, {"limit": 101},
    {"limit": True}, {"limit": 1.5}, {"tags": "studio"}, {"tags": [""]},
    {"tags": [None]}, {"tags": ["x"] * 9}, {"tags": ["x" * 65]},
    {"capability": "x" * 65}, {"group": ["core"]},
])
def test_invalid_filters_fail_clearly(arguments):
    with pytest.raises(ValueError):
        capability_catalog(**arguments)


def test_unknown_future_group_is_conservative(monkeypatch):
    from router import capability_catalog as module

    monkeypatch.setattr(module, "capability_manifests", lambda: [
        {"id": "future", "label": "Future", "group": "unknown", "permissions": []},
    ])
    record = module.capability_catalog()["plugins"][0]
    assert record["execution_modes"] == []
    assert record["transports"] == []
    assert record["potential_effects"] == ["unspecified"]
    assert module.capability_catalog(mode="factory")["plugins"] == []


def test_metadata_mutation_and_environment_cannot_leak_into_future_results(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "not-a-real-secret-must-not-appear")
    first = capability_catalog()
    serialized = json.dumps(first)
    assert "not-a-real-secret-must-not-appear" not in serialized
    first["execution_modes"]["factory"]["limitations"].clear()
    first["plugins"][0]["permissions"].append("changed")
    first["transports"]["webmcp"]["limitations"].clear()
    second = capability_catalog()
    assert second["execution_modes"]["factory"]["limitations"]
    assert second["transports"]["webmcp"]["limitations"]
    assert "changed" not in second["plugins"][0]["permissions"]


def test_bundled_code_and_webmcp_need_no_extra_package_or_model_download(monkeypatch):
    monkeypatch.delenv("MULLM_ENABLE_CODE", raising=False)
    monkeypatch.delenv("MULLM_ENABLE_WEBMCP", raising=False)
    modules = {module["id"]: module for module in module_manifest()}
    for name in ("code", "webmcp"):
        assert modules[name]["package"] == "mullm"
        assert modules[name]["extra"] is None
        assert modules[name]["installed"] is True
        assert modules[name]["enabled"] is True
        assert modules[name]["requires_download"] is False
        assert modules[name]["installer"] == "bundled"
    assert "/factory" in modules["code"]["routes"]
    assert modules["webmcp"]["routes"] == ["/webmcp"]
    assert "off until explicitly enabled" in modules["webmcp"]["description"]


def test_disabling_module_metadata_does_not_claim_to_uninstall_bundled_code(monkeypatch):
    monkeypatch.setenv("MULLM_ENABLE_CODE", "false")
    code = next(module for module in module_manifest() if module["id"] == "code")
    assert code["installed"] is True
    assert code["enabled"] is False
    assert code["requires_download"] is False


async def test_catalog_http_filters_preserve_repeated_tags_and_validation(monkeypatch):
    from httpx import ASGITransport, AsyncClient

    import router.main as main

    monkeypatch.setattr(main.settings, "dev_mode", True)
    async with AsyncClient(transport=ASGITransport(app=main.app), base_url="http://test") as client:
        response = await client.get(
            "/api/plugins?mode=factory&transport=cli&tag=repository&tag=factory"
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["schema_version"] == 1
        assert [record["id"] for record in payload["plugins"]] == ["code"]
        assert payload["filters"]["tags"] == ["repository", "factory"]
        for query in ("mode=unknown", "transport=stdio", "limit=0", "limit=bad",
                      "capability=" + "x" * 65, "&".join(["tag=x"] * 9)):
            invalid = await client.get("/api/plugins?" + query)
            assert invalid.status_code == 422, invalid.text


async def test_catalog_discovery_does_not_bypass_server_authentication(monkeypatch):
    from httpx import ASGITransport, AsyncClient

    import router.main as main

    monkeypatch.setattr(main.settings, "dev_mode", False)
    monkeypatch.setattr(main.settings, "api_key", "catalog-test-only")
    async with AsyncClient(transport=ASGITransport(app=main.app), base_url="http://test") as client:
        assert (await client.get("/api/plugins")).status_code == 401
        authenticated = await client.get(
            "/api/plugins?capability=chat", headers={"Authorization": "Bearer catalog-test-only"}
        )
        assert authenticated.status_code == 200
        assert authenticated.json()["plugins"][0]["id"] == "chat"


async def test_bundled_module_install_requests_reject_before_creating_jobs(monkeypatch):
    from httpx import ASGITransport, AsyncClient

    import router.jobs as jobs
    import router.main as main
    import router.studio_installer as installer

    def forbidden(*args, **kwargs):
        raise AssertionError("Bundled modules must not start jobs or installers")

    monkeypatch.setattr(main.settings, "dev_mode", True)
    monkeypatch.setattr(jobs, "create_job", forbidden)
    monkeypatch.setattr(installer, "install_studio_assets", forbidden)
    async with AsyncClient(transport=ASGITransport(app=main.app), base_url="http://test") as client:
        for module in ("core", "code", "webmcp"):
            response = await client.post(f"/api/modules/{module}/install")
            assert response.status_code == 400
            assert "already bundled" in response.json()["detail"]
