"""Production profile release gates: managed dependencies, immutable images and private control plane."""
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
PRODUCTION_COMPOSE = ROOT / "infra" / "compose" / "compose.production.yaml"
PRODUCTION_CADDY = ROOT / "infra" / "caddy" / "Caddyfile.production"
STABLE_EDGE_FRAGMENT = ROOT / "infra" / "caddy" / "stable-cloud-bi.fragment"


def production_compose():
    return yaml.safe_load(PRODUCTION_COMPOSE.read_text(encoding="utf-8"))


def test_production_profile_has_no_local_stateful_or_identity_services():
    services = production_compose()["services"]
    assert {"postgres", "redis", "keycloak"}.isdisjoint(services)
    assert {"caddy", "web", "api", "platform-api", "migrate", "scheduler", "sync-worker", "export-worker"} <= set(services)


def test_only_caddy_is_published_on_a_private_upstream_port_and_services_are_hardened():
    services = production_compose()["services"]
    published = {name: service.get("ports", []) for name, service in services.items() if service.get("ports")}
    assert set(published) == {"caddy"}
    assert len(published["caddy"]) == 1
    assert "${BI_PRIVATE_BIND_IP:?" in published["caddy"][0]
    assert published["caddy"][0].endswith(":18080:8080")
    for name in {"web", "api", "platform-api", "scheduler", "sync-worker", "export-worker"}:
        service = services[name]
        assert "build" not in service
        assert service.get("read_only") is True
        assert "no-new-privileges:true" in service.get("security_opt", [])
        assert "ALL" in service.get("cap_drop", [])
        assert service.get("image")


def test_worker_pools_have_independent_bounded_resources_and_queues():
    services = production_compose()["services"]
    for name, queue in (("sync-worker", "sync"), ("export-worker", "exports")):
        service = services[name]
        assert f"apps/{name}/main.py" in service["command"]
        worker_source = (ROOT / "apps" / name / "main.py").read_text(encoding="utf-8")
        assert queue in worker_source
        limits = service.get("deploy", {}).get("resources", {}).get("limits", {})
        assert limits.get("cpus") and limits.get("memory")


def test_worker_and_scheduler_health_depends_on_live_heartbeat():
    services = production_compose()["services"]
    for name in ("scheduler", "sync-worker", "export-worker"):
        assert services[name]["healthcheck"]["test"][-1] == "scripts/check-worker.py"


def test_private_bi_caddy_routes_only_trusted_edge_marker_without_claiming_edge_tls():
    source = PRODUCTION_CADDY.read_text(encoding="utf-8")
    assert "header X-BI-Entry tenant" in source
    assert "header X-BI-Entry platform" in source
    assert ":8080" in source
    assert "remote_ip" not in source
    assert "tls internal" not in source
    assert source.index("header X-BI-Entry tenant") < source.index("respond 421")
    assert source.index("header X-BI-Entry platform") < source.index("respond 421")
    assert "respond 404" in source


def test_existing_stable_cloud_edge_fragment_keeps_ip_ports_separate_and_restricts_platform():
    source = STABLE_EDGE_FRAGMENT.read_text(encoding="utf-8")
    assert "{$BI_PUBLIC_IP}:18443" in source
    assert "{$BI_PUBLIC_IP}:19443" in source
    assert "{$BI_PUBLIC_IP}:443" not in source
    assert "remote_ip {$BI_PLATFORM_ALLOWED_CIDRS}" in source
    assert "{$BI_UPSTREAM_PRIVATE_ADDR}:18080" in source
    assert "header_up X-BI-Entry tenant" in source
    assert "header_up X-BI-Entry platform" in source
    assert "X-Forwarded-Host {hostport}" in source
    assert "respond 403" in source
    platform_site = source[source.index("{$BI_PUBLIC_IP}:19443"):]
    assert platform_site.index("respond 403") < platform_site.index("reverse_proxy")


def test_release_guard_requires_digest_pinned_images_and_real_hosts(monkeypatch):
    for name, value in {
        "BI_PYTHON_IMAGE": "registry.example.com/bi/python@sha256:" + "a" * 64,
        "BI_WEB_IMAGE": "registry.example.com/bi/web@sha256:" + "b" * 64,
        "BI_CADDY_IMAGE": "registry.example.com/bi/caddy@sha256:" + "c" * 64,
        "BI_PUBLIC_IP": "192.0.2.16",
        "BI_TENANT_PUBLIC_ORIGIN": "https://192.0.2.16:18443",
        "BI_PLATFORM_PUBLIC_ORIGIN": "https://192.0.2.16:19443",
        "BI_PLATFORM_ALLOWED_CIDRS": "192.0.2.20/8",
        "BI_PRIVATE_BIND_IP": "192.0.2.27",
        "BI_UPSTREAM_PRIVATE_ADDR": "192.0.2.27",
    }.items():
        monkeypatch.setenv(name, value)

    import runpy

    guard = runpy.run_path(str(ROOT / "scripts" / "check-production-config.py"))
    errors = guard["validate_release_environment"]()
    assert errors == []
    monkeypatch.setenv("BI_WEB_IMAGE", "registry.example.com/bi/web:latest")
    assert "BI_WEB_IMAGE must end with @sha256:<64 hex>" in guard["validate_release_environment"]()
    monkeypatch.setenv("BI_WEB_IMAGE", "registry.example.com/bi/web@sha256:" + "b" * 64)
    monkeypatch.setenv("BI_PRIVATE_BIND_IP", "0.0.0.0")
    assert "BI_PRIVATE_BIND_IP must be a private IPv4 address" in guard["validate_release_environment"]()
    monkeypatch.setenv("BI_PRIVATE_BIND_IP", "192.0.2.27")
    monkeypatch.setenv("BI_UPSTREAM_PRIVATE_ADDR", "192.0.2.28")
    assert "BI_UPSTREAM_PRIVATE_ADDR must match BI_PRIVATE_BIND_IP" in guard["validate_release_environment"]()
    monkeypatch.setenv("BI_UPSTREAM_PRIVATE_ADDR", "192.0.2.27")
    monkeypatch.setenv("BI_PLATFORM_PUBLIC_ORIGIN", "https://192.0.2.16:18443")
    assert "BI_PLATFORM_PUBLIC_ORIGIN must be https://BI_PUBLIC_IP:19443 with no path" in guard["validate_release_environment"]()
