"""Verify container security properties of a running Compose stack (Gate 6).

Checks each running container of a Compose project for:
  * no Docker socket mount (and no privileged mode);
  * loopback-only published ports;
  * a non-root runtime user for application services.

The official PostgreSQL image is the documented upstream exception: its entry
point starts as root and drops to the ``postgres`` user for the server. All
first-party application images must declare a non-root USER.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from typing import Any

APP_SERVICES = {
    "api",
    "web",
    "mcp",
    "payment_simulator",
    "proxy",
    "oracle_service",
}
ACCEPTED_ROOT_SERVICES = {"postgres"}


def _docker(*args: str) -> str:
    result = subprocess.run(
        ["docker", *args], capture_output=True, text=True, timeout=120, check=False
    )
    if result.returncode != 0:
        raise SystemExit(f"docker {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout


def _running_containers(project: str) -> list[str]:
    output = _docker(
        "ps",
        "--filter",
        f"label=com.docker.compose.project={project}",
        "--format",
        "{{.Names}}",
    )
    return [line.strip() for line in output.splitlines() if line.strip()]


def inspect_container(name: str) -> dict[str, Any]:
    return json.loads(_docker("inspect", name))[0]


def verify(project: str) -> list[str]:
    failures: list[str] = []
    names = _running_containers(project)
    if not names:
        return [f"no running containers found for compose project {project!r}"]
    checked: list[str] = []
    for name in names:
        container = inspect_container(name)
        service = str((container.get("Config", {}).get("Labels") or {}).get(
            "com.docker.compose.service", ""
        ))
        user = str(container.get("Config", {}).get("User") or "")
        host = container.get("HostConfig") or {}
        checked.append(f"{name} (service={service or '?'}, user={user or 'image-default'})")
        if host.get("Privileged"):
            failures.append(f"{name}: privileged mode is enabled")
        for mount in container.get("Mounts") or []:
            destination = str(mount.get("Destination") or "")
            source = str(mount.get("Source") or "")
            if "docker.sock" in destination or "docker.sock" in source:
                failures.append(f"{name}: mounts the Docker socket")
        for port, bindings in (container.get("NetworkSettings", {}).get("Ports") or {}).items():
            for binding in bindings or []:
                if binding.get("HostIp") not in {"127.0.0.1", "::1"}:
                    failures.append(
                        f"{name}: port {port} published on {binding.get('HostIp')!r}"
                    )
        if service in APP_SERVICES and user in {"", "0", "root"}:
            failures.append(f"{name}: application service runs as root")
        if service in ACCEPTED_ROOT_SERVICES and user in {"", "0", "root"}:
            checked.append(f"  note: {service} uses the upstream image entrypoint drop")
    print(f"compose project {project}: {len(names)} running container(s)")
    for line in checked:
        print(f"  {line}")
    return failures


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", required=True)
    args = parser.parse_args()
    failures = verify(args.project)
    if failures:
        for failure in failures:
            print(f"FAIL: {failure}", file=sys.stderr)
        return 1
    print("PASS: no Docker socket, no privileged container, loopback-only ports, app non-root")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
