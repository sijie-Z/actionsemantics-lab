"""Gate 6 supervisor container posture/inventory check for compose project asl-g6sup."""

from __future__ import annotations

import json
import subprocess
import sys
from typing import Any

PROJECT = "asl-g6sup"
APP_USERS = {
    "api": "app",
    "mcp": "app",
    "payment_simulator": "app",
    "proxy": "app",
    "oracle_service": "app",
    "migrate": "app",
    "migrate_provider": "app",
    "web": "node",
}
UPSTREAM_EXCEPTION = {"postgres", "postgres_provider"}

FAILURES: list[str] = []
RESULTS: list[dict[str, Any]] = []


def record(name: str, ok: bool, detail: Any) -> None:
    RESULTS.append({"check": name, "result": "PASS" if ok else "FAIL", "detail": detail})
    if not ok:
        FAILURES.append(f"{name}: {detail}")


def docker(*args: str) -> str:
    result = subprocess.run(
        ["docker", *args], capture_output=True, text=True, timeout=120, check=False
    )
    if result.returncode != 0:
        raise SystemExit(f"docker {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout


def main() -> int:
    names = [
        line.strip()
        for line in docker(
            "ps",
            "-a",
            "--filter",
            f"label=com.docker.compose.project={PROJECT}",
            "--format",
            "{{.Names}}",
        ).splitlines()
        if line.strip()
    ]
    record("containers found for project", bool(names), names)
    if not names:
        print(json.dumps({"results": RESULTS, "failures": FAILURES}, indent=2))
        return 1

    inspect = json.loads(docker("inspect", *names))
    host_bindings: list[tuple[str, str, str]] = []
    oracle_db_holders: list[str] = []
    oracle_provider_holders: list[str] = []
    env_by_service: dict[str, dict[str, str]] = {}

    for container in inspect:
        name = str(container.get("Name", "")).lstrip("/")
        service = str(
            (container.get("Config", {}).get("Labels") or {}).get(
                "com.docker.compose.service", ""
            )
        )
        config = container.get("Config") or {}
        host = container.get("HostConfig") or {}
        state = container.get("State") or {}
        user = str(config.get("User") or "")
        env = {}
        for item in config.get("Env") or []:
            key, _, value = str(item).partition("=")
            env[key] = value
        env_by_service[service] = env

        record(f"{name}: not privileged", not host.get("Privileged"), host.get("Privileged"))
        mounts = container.get("Mounts") or []
        socket_mounts = [
            mount
            for mount in mounts
            if "docker.sock" in str(mount.get("Source") or "")
            or "docker.sock" in str(mount.get("Destination") or "")
        ]
        record(f"{name}: no Docker socket mount", not socket_mounts, socket_mounts)
        security_opt = host.get("SecurityOpt") or []
        record(
            f"{name}: no-new-privileges:true",
            any("no-new-privileges:true" in str(item) for item in security_opt),
            security_opt,
        )
        cap_drop = host.get("CapDrop") or []
        if service in UPSTREAM_EXCEPTION:
            # The official postgres image is the documented upstream exception.
            record(
                f"{name}: upstream image cap_drop exception recorded",
                True,
                cap_drop,
            )
        else:
            record(f"{name}: cap_drop ALL", "ALL" in cap_drop, cap_drop)

        expected_user = APP_USERS.get(service)
        if expected_user:
            record(
                f"{name}: runs as non-root {expected_user!r}",
                user == expected_user,
                {"user": user, "expected": expected_user},
            )
        elif service in UPSTREAM_EXCEPTION:
            record(
                f"{name}: upstream image documented root exception",
                user in {"", "0", "root"},
                {"user": user},
            )

        for port, bindings in ((container.get("NetworkSettings") or {}).get("Ports") or {}).items():
            for binding in bindings or []:
                host_bindings.append(
                    (name, str(port), str(binding.get("HostIp") or "") + ":" + str(binding.get("HostPort") or ""))
                )

        if "ORACLE_DATABASE_URL" in env:
            oracle_db_holders.append(service)
        if "ORACLE_PROVIDER_DATABASE_URL" in env:
            oracle_provider_holders.append(service)

        if service.startswith("migrate"):
            record(
                f"{name}: one-shot migrate exited 0",
                state.get("Status") == "exited" and int(state.get("ExitCode", -1)) == 0,
                {"status": state.get("Status"), "exit_code": state.get("ExitCode")},
            )

    record(
        "ORACLE_DATABASE_URL only in oracle_service",
        oracle_db_holders == ["oracle_service"],
        oracle_db_holders,
    )
    record(
        "ORACLE_PROVIDER_DATABASE_URL only in oracle_service",
        oracle_provider_holders == ["oracle_service"],
        oracle_provider_holders,
    )

    api_env = env_by_service.get("api", {})
    record(
        "api ASL_ORACLE_ADAPTER=http",
        api_env.get("ASL_ORACLE_ADAPTER") == "http",
        api_env.get("ASL_ORACLE_ADAPTER"),
    )
    record(
        "api ASL_ORACLE_HTTP_URL=http://oracle_service:58004",
        api_env.get("ASL_ORACLE_HTTP_URL") == "http://oracle_service:58004",
        api_env.get("ASL_ORACLE_HTTP_URL"),
    )
    record(
        "api has no ORACLE_DATABASE_URL",
        "ORACLE_DATABASE_URL" not in api_env,
        "ORACLE_DATABASE_URL" in api_env,
    )

    expected_bindings = {
        ("postgres", "65435"),
        ("web", "13003"),
    }
    actual = set()
    for name, port, binding in host_bindings:
        service = name.split("-1")[0].replace(f"{PROJECT}-", "")
        if service in {"postgres", "web"}:
            actual.add((service, binding.split(":")[-1]))
        record(
            f"{name}: published port {port} loopback-only",
            binding.split(":")[0] in {"127.0.0.1", "::1"},
            binding,
        )
    record(
        "published host ports are exactly postgres:65435 and web:13003",
        actual == expected_bindings,
        sorted(actual),
    )

    print(json.dumps({"results": RESULTS, "failures": FAILURES}, indent=2))
    return 0 if not FAILURES else 1


if __name__ == "__main__":
    sys.exit(main())
