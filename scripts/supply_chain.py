"""Generate and check the release supply-chain inventory.

Outputs:
  docs/09_delivery/sbom/python.cdx.json   CycloneDX 1.5 (licenses enriched)
  docs/09_delivery/sbom/web-licenses.json normalized Node license inventory
  docs/09_delivery/SUPPLY_CHAIN.md        human-readable audit

--check regenerates in memory and fails if the committed snapshot drifts.
"""

from __future__ import annotations

import difflib
import importlib.metadata
import json
import re
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SBOM_DIR = ROOT / "docs/09_delivery/sbom"
PY_SBOM = SBOM_DIR / "python.cdx.json"
WEB_LICENSES = SBOM_DIR / "web-licenses.json"
REPORT = ROOT / "docs/09_delivery/SUPPLY_CHAIN.md"

ALLOWED = {
    "MIT",
    "Apache-2.0",
    "BSD-2-Clause",
    "BSD-3-Clause",
    "ISC",
    "PSF-2.0",
    "Python-2.0",
    "MPL-2.0",
    "CC0-1.0",
    "Unlicense",
    "MIT-0",
}
REVIEW_KEYWORDS = ("LGPL", "CC-BY", "UNKNOWN", "MPL", "EPL", "CDDL")
DISALLOWED_KEYWORDS = ("AGPL", "GPL-3", "GPL-2", "SSPL", "BUSL", "Commons-Clause")

LICENSE_OVERRIDES = {
    # Optional wheel not installed by uv sync; PyPI metadata says BSD-3-Clause.
    "httpx2-jsfetch": "BSD-3-Clause",
    # Windows-only lock components; not installed on Linux CI.
    "pywin32": "PSF-2.0",
    "tzdata": "Apache-2.0",
}

CLASSIFIER_MAP = {
    "MIT License": "MIT",
    "Apache Software License": "Apache-2.0",
    "BSD License": "BSD-3-Clause",
    "ISC License (ISCL)": "ISC",
    "Python Software Foundation License": "PSF-2.0",
    "Mozilla Public License 2.0 (MPL 2.0)": "MPL-2.0",
    "GNU Lesser General Public License v3 (LGPLv3)": "LGPL-3.0-or-later",
}


def _normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _python_licenses() -> dict[tuple[str, str], str]:
    licenses: dict[tuple[str, str], str] = {}
    for dist in importlib.metadata.distributions():
        name = dist.metadata.get("Name")
        version = dist.version
        if not name or not version:
            continue
        expression = (dist.metadata.get("License-Expression") or "").strip()
        license_value = expression
        if not license_value:
            for classifier in dist.metadata.get_all("Classifier") or []:
                prefix = "License :: OSI Approved :: "
                if classifier.startswith(prefix):
                    license_value = CLASSIFIER_MAP.get(
                        classifier[len(prefix) :], classifier[len(prefix) :]
                    )
                    break
        if not license_value:
            raw = (dist.metadata.get("License") or "").strip()
            license_value = raw if 0 < len(raw) <= 80 else "UNKNOWN"
        licenses[(_normalize(name), version)] = license_value or "UNKNOWN"
    return licenses


def _python_sbom() -> dict[str, Any]:
    result = subprocess.run(
        [
            "uv",
            "export",
            "--format",
            "cyclonedx1.5",
            "--no-dev",
            "--no-emit-project",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "uv export failed")
    sbom = json.loads(result.stdout)
    licenses = _python_licenses()
    for component in sbom.get("components", []):
        name = _normalize(str(component.get("name", "")))
        version = str(component.get("version", ""))
        value = licenses.get((name, version), LICENSE_OVERRIDES.get(name, "UNKNOWN"))
        component["licenses"] = (
            [{"license": {"id": value}}] if value in ALLOWED else [{"license": {"name": value}}]
        )
    sbom["serialNumber"] = "urn:uuid:00000000-0000-4000-8000-000000000000"
    metadata = sbom.setdefault("metadata", {})
    metadata.pop("timestamp", None)
    sbom["components"] = sorted(sbom.get("components", []), key=lambda c: c.get("bom-ref", ""))
    return sbom


PLATFORM_PACKAGE_PREFIXES = (
    "@img/",
    "@esbuild/",
    "@next/swc-",
    "lightningcss-",
    "@rollup/",
    "@parcel/",
)
PLATFORM_SUFFIX = re.compile(
    r"[-_](linux|darwin|win32|windows|android|freebsd|openbsd|sunos|aix)[-_]",
    re.IGNORECASE,
)


def _is_platform_package(name: str) -> bool:
    return name.startswith(PLATFORM_PACKAGE_PREFIXES) or bool(PLATFORM_SUFFIX.search(name))


def _node_licenses() -> dict[str, list[str]]:
    pnpm = shutil.which("pnpm")
    if not pnpm:
        raise RuntimeError("pnpm is required to inventory Node dependencies")
    result = subprocess.run(
        [pnpm, "licenses", "list", "--json"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "pnpm licenses failed")
    raw = json.loads(result.stdout)
    normalized: dict[str, list[str]] = {}
    for license_name, packages in raw.items():
        items = []
        for package in packages:
            name = package.get("name", "")
            if _is_platform_package(name):
                # Optional native binaries differ by CI OS; reviewed separately in
                # DEPENDENCY_REVIEW.md so the snapshot is cross-platform.
                continue
            for version in package.get("versions", []):
                items.append(f"{name}@{version}")
        normalized[license_name] = sorted(set(items))
    return dict(sorted((name, items) for name, items in normalized.items() if items))


def _license_bucket(license_name: str) -> str:
    upper = license_name.upper()
    if "AGPL" in upper or "SSPL" in upper or "BUSL" in upper or "COMMONS-CLAUSE" in upper:
        return "DISALLOWED"
    if (
        re.search(r"(?<!L)GPL(?:[- ]?V?[23])", upper)
        or re.search(r"(?<!L)GPL$", upper)
        or "GNU GENERAL PUBLIC LICENSE" in upper
    ):
        return "DISALLOWED"
    tokens = [
        token.strip() for token in re.split(r"\s+(?:AND|OR|WITH)\s+|[()]", upper) if token.strip()
    ]
    if any(keyword in upper for keyword in ("LGPL", "CC-BY", "EPL", "CDDL", "UNKNOWN")):
        return "REVIEW"
    allowed_upper = {item.upper() for item in ALLOWED}
    if tokens and all(token in allowed_upper for token in tokens):
        return "ALLOWED"
    return "REVIEW"


def _report(sbom: dict[str, Any], web: dict[str, list[str]]) -> str:
    counts: Counter[str] = Counter()
    unknown: list[str] = []
    for component in sbom.get("components", []):
        license_name = (
            (component.get("licenses") or [{}])[0].get("license", {}).get("id")
            or (component.get("licenses") or [{}])[0].get("license", {}).get("name")
            or "UNKNOWN"
        )
        counts[license_name] += 1
        if _license_bucket(license_name) == "REVIEW":
            unknown.append(f"{component.get('name')}@{component.get('version')}: {license_name}")
    web_counts = {name: len(packages) for name, packages in web.items()}
    review_web = [
        f"{name} ({len(packages)}): {', '.join(packages[:6])}"
        for name, packages in web.items()
        if _license_bucket(name) != "ALLOWED"
    ]
    lines = [
        "# Supply-chain inventory",
        "",
        "Generated by `scripts/supply_chain.py --write`. Do not hand-edit.",
        "",
        "## Python (uv.lock, runtime)",
        "",
        f"- Components: {len(sbom.get('components', []))}",
        "",
        "| License | Components |",
        "|---|---:|",
    ]
    for name, count in sorted(counts.items()):
        lines.append(f"| {name} | {count} |")
    lines += ["", "### Python components needing review", ""]
    lines += [f"- {item}" for item in unknown] or ["- none"]
    lines += [
        "",
        "## Node (pnpm workspace)",
        "",
        "| License | Packages |",
        "|---|---:|",
    ]
    for name, count in sorted(web_counts.items()):
        lines.append(f"| {name} | {count} |")
    lines += ["", "### Node groups needing review", ""]
    lines += [f"- {item}" for item in review_web] or ["- none"]
    lines += [
        "",
        "## Policy",
        "",
        "- ALLOWED: MIT, Apache-2.0, BSD-2/3-Clause, ISC, PSF-2.0, Python-2.0, MPL-2.0, CC0-1.0, Unlicense.",
        "- REVIEW: LGPL, CC-BY, EPL, CDDL, unknown or compound expressions.",
        "- DISALLOWED: AGPL/GPL/SSPL/BUSL/Commons-Clause; release must stop.",
        "",
        "Review is a human step: LGPL/CC-BY can be acceptable for local test tooling but",
        "must be recorded before distribution. The generated SBOM is a snapshot of the",
        "lockfiles; regenerate after dependency changes.",
        "",
        "Platform-specific optional binaries (for example `@img/sharp-*`, `@esbuild/*`",
        "and `@next/swc-*`) are excluded so this snapshot is OS-independent; the",
        "reviewed LGPL/Apache entries are recorded in `DEPENDENCY_REVIEW.md`.",
        "",
    ]
    return "\n".join(lines)


def _disallowed_licenses(sbom: dict[str, Any], web: dict[str, list[str]]) -> list[str]:
    found: list[str] = []
    for component in sbom.get("components", []):
        license_name = (
            (component.get("licenses") or [{}])[0].get("license", {}).get("id")
            or (component.get("licenses") or [{}])[0].get("license", {}).get("name")
            or "UNKNOWN"
        )
        if _license_bucket(license_name) == "DISALLOWED":
            found.append(f"{component.get('name')}@{component.get('version')}: {license_name}")
    for license_name in web:
        if _license_bucket(license_name) == "DISALLOWED":
            found.append(f"node license group {license_name}")
    return sorted(found)


def main() -> int:
    check = "--check" in sys.argv
    SBOM_DIR.mkdir(parents=True, exist_ok=True)
    sbom = _python_sbom()
    web = _node_licenses()
    disallowed = _disallowed_licenses(sbom, web)
    if disallowed:
        print("Disallowed licenses found; release must stop:")
        for item in disallowed:
            print(f"- {item}")
        return 1
    py_text = json.dumps(sbom, indent=2, sort_keys=False) + "\n"
    web_text = json.dumps(web, indent=2) + "\n"
    report = _report(sbom, web)
    if check:
        expected = {
            PY_SBOM: py_text,
            WEB_LICENSES: web_text,
            REPORT: report,
        }
        stale = [
            str(path.relative_to(ROOT))
            for path, text in expected.items()
            if not path.exists() or path.read_text(encoding="utf-8") != text
        ]
        if stale:
            print("Supply-chain snapshot is stale:", ", ".join(stale))
            for path, text in expected.items():
                if str(path.relative_to(ROOT)) in stale and path.exists():
                    diff = list(
                        difflib.unified_diff(
                            path.read_text(encoding="utf-8").splitlines(),
                            text.splitlines(),
                            fromfile=f"committed/{path.name}",
                            tofile=f"generated/{path.name}",
                            n=1,
                        )
                    )
                    print("\n".join(diff[:30]))
            print("Run: uv run python scripts/supply_chain.py --write")
            return 1
        print("Supply-chain snapshot is current")
        return 0
    PY_SBOM.write_text(py_text, encoding="utf-8", newline="\n")
    WEB_LICENSES.write_text(web_text, encoding="utf-8", newline="\n")
    REPORT.write_text(report, encoding="utf-8", newline="\n")
    print(
        f"Wrote {PY_SBOM.relative_to(ROOT)}, {WEB_LICENSES.relative_to(ROOT)}, {REPORT.relative_to(ROOT)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
