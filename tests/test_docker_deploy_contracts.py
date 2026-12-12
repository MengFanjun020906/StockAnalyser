# -*- coding: utf-8 -*-
"""Deployment contract tests for Dockerfile / compose / .dockerignore.

These guard the pre-launch hardening decisions so they cannot silently regress:
loopback-only port publishing, real health checks, resource limits, and a build
context that excludes secrets and runtime data.
"""

from __future__ import annotations

from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
COMPOSE_PATH = REPO_ROOT / "docker" / "docker-compose.yml"
DOCKERFILE_PATH = REPO_ROOT / "docker" / "Dockerfile"
DOCKERIGNORE_PATH = REPO_ROOT / ".dockerignore"


def _compose() -> dict:
    return yaml.safe_load(COMPOSE_PATH.read_text(encoding="utf-8"))


def _published_hosts(service: dict) -> list[str]:
    hosts = []
    for entry in service.get("ports", []) or []:
        text = str(entry)
        hosts.append(text.rsplit(":", 2)[0] if text.count(":") >= 2 else "")
    return hosts


def test_compose_publishes_ports_on_loopback_only() -> None:
    services = _compose()["services"]
    for name in ("neo4j", "ollama", "postgres", "server"):
        hosts = _published_hosts(services[name])
        assert hosts, f"{name} should publish its port for local reverse proxy access"
        for host in hosts:
            assert "127.0.0.1" in host, f"{name} must not publish to all interfaces: {host}"


def test_non_http_services_disable_docker_healthcheck() -> None:
    services = _compose()["services"]
    for name in ("analyzer", "sentinel"):
        assert services[name]["healthcheck"]["disable"] is True


def test_compose_sets_per_service_memory_limits() -> None:
    services = _compose()["services"]
    for name in ("analyzer", "sentinel", "server"):
        limits = services[name]["deploy"]["resources"]["limits"]["memory"]
        assert str(limits).strip(), f"{name} should declare a memory limit"


def test_dockerfile_healthcheck_does_not_fake_success() -> None:
    content = DOCKERFILE_PATH.read_text(encoding="utf-8")
    healthcheck = content.split("HEALTHCHECK", 1)[1]
    assert "sys.exit(0)" not in healthcheck
    assert "/api/health" in healthcheck


def test_dockerignore_excludes_secrets_and_runtime_data() -> None:
    lines = {
        line.strip()
        for line in DOCKERIGNORE_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    }
    for pattern in (".env", "data/", "logs/", "reports/", "*.db"):
        assert pattern in lines, f".dockerignore should exclude {pattern}"
