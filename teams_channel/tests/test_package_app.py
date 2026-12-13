import importlib.util
import json
import struct
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("package_app", ROOT / "scripts" / "package_app.py")
package_app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(package_app)

ENV = {
    "TEAMS_APP_ID": "8d1a1c5e-3a0e-4c4b-9a59-6f1f0c2b7a11",
    "BOT_ID": "0f6c2b0e-9a3d-4d0e-8f5a-2b7c1e4d9a22",
    "BOT_DOMAIN": "1-2-3-4.sslip.io",
}


def test_package_builds_zip_with_manifest_and_icons_at_root(tmp_path):
    out = package_app.build(tmp_path / "app.zip", ENV)
    with zipfile.ZipFile(out) as z:
        assert sorted(z.namelist()) == ["color.png", "manifest.json", "outline.png"]
        m = json.loads(z.read("manifest.json"))
    assert m["id"] == ENV["TEAMS_APP_ID"]
    assert m["bots"][0]["botId"] == ENV["BOT_ID"]
    assert m["validDomains"] == [ENV["BOT_DOMAIN"]]
    assert m["version"] == "1.0.0"
    assert "${{" not in json.dumps(m)
    # Teams rechaza la carga de una app con scope "team" sin esta declaración (manifiesto ≥ 1.25). Además, con
    # 1.25+ el campo viejo `supportedChannelTypes` bloquea la carga.
    assert m["supportsChannelFeatures"] == "tier1"
    assert "supportedChannelTypes" not in m
    personal = next(cl for cl in m["bots"][0]["commandLists"] if cl["scopes"] == ["personal"])
    assert {c["title"] for c in personal["commands"]} == {
        "tools",
        "perfil",
        "olvidar",
        "nuevo",
        "historial",
        "grafo",
        "ayuda",
    }


def test_package_requires_variables_and_valid_guids():
    with pytest.raises(SystemExit, match="Faltan variables"):
        package_app.render((ROOT / "appPackage" / "manifest.json").read_text(encoding="utf-8"), {})
    with pytest.raises(SystemExit, match="GUID"):
        package_app.render("${{BOT_ID}}", {**ENV, "BOT_ID": "no-es-guid"})
    with pytest.raises(SystemExit, match="dominio"):
        package_app.render("${{BOT_DOMAIN}}", {**ENV, "BOT_DOMAIN": "https://x.io"})


@pytest.mark.parametrize(("name", "size"), [("color.png", 192), ("outline.png", 32)])
def test_icons_have_teams_sizes(name, size):
    data = (ROOT / "appPackage" / name).read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    w, h = struct.unpack(">II", data[16:24])
    assert (w, h) == (size, size)


@pytest.mark.parametrize("bad", ["banana", "1.0", "v1.0.1", "1.0.1-beta"])
def test_package_rejects_non_semver_app_version(tmp_path, bad):
    with pytest.raises(SystemExit, match="APP_VERSION"):
        package_app.build(tmp_path / "app.zip", {**ENV, "APP_VERSION": bad})


def test_package_accepts_version_bump(tmp_path):
    out = package_app.build(tmp_path / "app.zip", {**ENV, "APP_VERSION": "1.0.1"})
    with zipfile.ZipFile(out) as z:
        assert json.loads(z.read("manifest.json"))["version"] == "1.0.1"
