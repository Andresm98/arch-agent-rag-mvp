"""Empaqueta la app de Teams: sustituye placeholders del manifiesto y genera build/appPackage.zip.

Variables de entorno:
  TEAMS_APP_ID  GUID de la app de Teams, fijo por entorno (p. ej. `python -c "import uuid;print(uuid.uuid4())"`)
  BOT_ID        App ID de la app registration de Entra ID (sale de infra/teams-bot: output del Terraform)
  BOT_DOMAIN    Dominio público del hosting, sin https:// (p. ej. 1-2-3-4.sslip.io)
  APP_VERSION   Opcional, semver (por defecto 1.0.0)

Uso: python scripts/package_app.py [--out build/appPackage.zip]
El manifiesto no contiene nada del hosting salvo el dominio (ADR-0002 §14).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import uuid
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP_DIR = ROOT / "appPackage"
PLACEHOLDER = re.compile(r"\$\{\{([A-Z0-9_]+)\}\}")
DEFAULTS = {"APP_VERSION": "1.0.0"}
GUID_VARS = ("TEAMS_APP_ID", "BOT_ID")
SEMVER = re.compile(r"\d+\.\d+\.\d+")


def render(template: str, env: dict[str, str]) -> str:
    missing = sorted({m for m in PLACEHOLDER.findall(template) if not (env.get(m) or DEFAULTS.get(m))})
    if missing:
        raise SystemExit(f"Faltan variables para el manifiesto: {', '.join(missing)}")
    for var in GUID_VARS:
        if var in env and env[var]:
            try:
                uuid.UUID(env[var])
            except ValueError as exc:
                raise SystemExit(f"{var} debe ser un GUID válido") from exc
    version = env.get("APP_VERSION") or DEFAULTS["APP_VERSION"]
    if not SEMVER.fullmatch(version):
        raise SystemExit("APP_VERSION debe ser semver MAYOR.MENOR.PARCHE (p. ej. 1.0.1)")
    domain = env.get("BOT_DOMAIN", "")
    if domain.startswith(("http://", "https://")) or "/" in domain:
        raise SystemExit("BOT_DOMAIN es solo el dominio (sin esquema ni ruta)")
    return PLACEHOLDER.sub(lambda m: env.get(m.group(1)) or DEFAULTS[m.group(1)], template)


def validate(manifest: dict) -> None:
    """Chequeos mínimos de límites de Teams (la validación completa la hace el Agents Toolkit / Developer Portal)."""
    assert len(manifest["name"]["short"]) <= 30, "name.short > 30"
    assert len(manifest["description"]["short"]) <= 80, "description.short > 80"
    assert len(manifest["description"]["full"]) <= 4000, "description.full > 4000"
    for bot in manifest["bots"]:
        for cl in bot.get("commandLists", []):
            assert len(cl["commands"]) <= 10, "más de 10 comandos por lista"
            for c in cl["commands"]:
                assert len(c["title"]) <= 32 and len(c["description"]) <= 128, f"comando demasiado largo: {c}"
    for icon in manifest["icons"].values():
        assert (APP_DIR / icon).is_file(), f"falta el ícono {icon}"


def build(out: Path, env: dict[str, str]) -> Path:
    manifest = json.loads(render((APP_DIR / "manifest.json").read_text(encoding="utf-8"), env))
    validate(manifest)
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:  # todo en la raíz del zip, como exige Teams
        z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        for icon in manifest["icons"].values():
            z.write(APP_DIR / icon, icon)
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=ROOT / "build" / "appPackage.zip")
    args = parser.parse_args()
    path = build(args.out, dict(os.environ))
    print(f"paquete listo: {path}")


if __name__ == "__main__":
    sys.exit(main())
