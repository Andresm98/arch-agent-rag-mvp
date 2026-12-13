"""Guardarraíles G1/G2/G4 del ADR-0002 §11, verificados sobre el código fuente (además de ruff TID251)."""

import ast
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "src" / "astro_teams"

CLOUD_SDKS = (
    "boto3",
    "botocore",
    "aiobotocore",
    "google.cloud",
    "azure.storage",
    "azure.cosmos",
    "azure.keyvault",
    "supabase",
)
CORE_FORBIDDEN = ("microsoft_agents", "fastapi", "starlette", "httpx", "asyncpg", *CLOUD_SDKS)


def _imports(path: Path) -> set[str]:
    mods: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            mods.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            mods.add(node.module)
    return mods


def _offenders(files, forbidden) -> list[str]:
    return [
        f"{f.relative_to(ROOT)} → {m}"
        for f in files
        for m in _imports(f)
        if any(m == b or m.startswith(b + ".") for b in forbidden)
    ]


def test_g1_no_cloud_sdk_anywhere_in_the_package():
    assert _offenders(PKG.rglob("*.py"), CLOUD_SDKS) == []


def test_g1_no_cloud_sdk_in_dependencies():
    deps = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["dependencies"]
    assert not [d for d in deps if any(d.lower().startswith(s.replace(".", "-")) for s in CLOUD_SDKS)]


def test_g2_core_does_not_know_microsoft_sdk_nor_io():
    core = [*(PKG / "domain").rglob("*.py"), *(PKG / "application").rglob("*.py")]
    assert core, "no se encontraron archivos del núcleo"
    assert _offenders(core, CORE_FORBIDDEN) == []


def test_g2_microsoft_sdk_only_in_allowed_layers():
    allowed = ("entrypoints", "infrastructure/teams", "infrastructure\\teams")
    files = [f for f in PKG.rglob("*.py") if not any(a in str(f.relative_to(PKG)) for a in allowed)]
    assert _offenders(files, ("microsoft_agents",)) == []
