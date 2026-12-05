import pytest

from zavisha_core.tech_profiles import SECRET_PATTERNS, is_secret_path


def test_pattern_list_is_the_agreed_one():
    assert SECRET_PATTERNS == (".env", ".env.*", "app/etc/env.php", "auth.json", "*.pem", "*.key", "*.p12",
                               "*.pfx", "id_rsa*", "secrets.*", "credentials*", "*.tfstate")


@pytest.mark.parametrize("rel", [
    ".env", ".env.local", "app/etc/env.php", "shop/app/etc/env.php", "auth.json", "a/b/server.pem",
    "k.key", "x.p12", "x.pfx", "id_rsa", "id_rsa.pub", "secrets.yml", "credentials.json", "infra/prod.tfstate",
    "APP\\ETC\\ENV.PHP", "Dir\\.ENV", "config/Credentials.xml", "credentials/readme.txt",
])
def test_secret_paths(rel):
    assert is_secret_path(rel)


@pytest.mark.parametrize("rel", ["", "app/etc/config.php", "src/env.php", "README.md", "src/environment.ts",
                                 "docs/auth.md", "app/code/Foo/Model.php", "keys.md"])
def test_non_secret_paths(rel):
    assert not is_secret_path(rel)


# --- detection and inventory ---------------------------------------------------------------------------
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

from zavisha_core import tech_profiles
from zavisha_core.tech_profiles import SKIP_DIRS, detect_profiles, inventory

STACKS = Path(__file__).parent / "fixtures" / "stacks"
SCRIPT = Path(__file__).parent.parent / "plugins" / "architect" / "scripts" / "as_is_inventory.py"


def test_detect_each_profile():
    assert detect_profiles(STACKS / "magento") == ["magento2"]
    assert detect_profiles(STACKS / "python") == ["python"]
    assert detect_profiles(STACKS / "jsts") == ["jsts"]
    assert detect_profiles(STACKS / "monorepo") == ["jsts", "monorepo"]


def test_detect_monorepo_by_two_pyprojects(tmp_path):
    for sub in ("a", "b"):
        (tmp_path / sub).mkdir()
        (tmp_path / sub / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")
    assert detect_profiles(tmp_path) == ["monorepo"]


def test_magento_modules_and_sequence():
    inv = inventory(STACKS / "magento")
    mods = {m.name: m for m in inv.modules}
    assert set(mods) == {"Acme_Catalog", "Acme_Orders"}
    assert mods["Acme_Orders"].depends_on == ["Acme_Catalog"]
    assert mods["Acme_Catalog"].depends_on == []
    assert mods["Acme_Orders"].path == "app/code/Acme/Orders"
    assert mods["Acme_Orders"].evidence == "app/code/Acme/Orders/etc/module.xml:3"
    assert "table acme_order_export" in inv.data_stores


def test_magento_webapi_routes():
    inv = inventory(STACKS / "magento")
    assert "webapi POST /V1/acme/orders" in inv.integrations
    assert "webapi GET /V1/acme/orders/:id" in inv.integrations
    assert "queue acme.order.export" in inv.integrations


def test_python_entry_points():
    inv = inventory(STACKS / "python")
    assert [m.name for m in inv.modules] == ["shop"]
    assert inv.entry_points == ["shop-cli = shop.cli:main (pyproject.toml:6)"]
    assert inv.integrations == ["requests"]


def test_jsts_workspaces():
    inv = inventory(STACKS / "monorepo")
    mods = {m.name: m for m in inv.modules}
    assert set(mods) == {"@acme/core", "@acme/web"}
    assert mods["@acme/web"].depends_on == ["@acme/core"]
    assert mods["@acme/core"].evidence == "packages/core/package.json:1"
    assert "packages/core/index.js (packages/core/package.json:1)" in inv.entry_points
    assert inv.integrations == ["pg"]
    single = inventory(STACKS / "jsts")
    assert single.integrations == ["axios"]
    assert any(e.startswith("dist/index.js") for e in single.entry_points)
    assert any(e.startswith("bin/app.js") for e in single.entry_points)


def test_secret_files_listed_not_read(tmp_path, monkeypatch, capsys):
    root = tmp_path / "shop"
    shutil.copytree(STACKS / "magento", root)
    (root / ".env").write_text("TOKEN=SYNTHETIC-SECRET-123\n", encoding="utf-8")
    assert (root / "app" / "etc" / "env.php").is_file()
    real = Path.read_text
    opened: list[str] = []

    def spy(self, *a, **k):
        opened.append(Path(self).as_posix())
        return real(self, *a, **k)

    monkeypatch.setattr(Path, "read_text", spy)
    inv = inventory(root)
    assert opened, "inventory should read non-secret files"
    assert not any(p.endswith("env.php") or p.endswith(".env") for p in opened)
    assert "app/etc/env.php" in inv.excluded and ".env" in inv.excluded
    monkeypatch.undo()
    out = json.dumps(inv.to_dict())
    assert "SYNTHETIC-SECRET-123" not in out
    proc = subprocess.run([sys.executable, str(SCRIPT), "--root", str(root)], capture_output=True, text=True,
                          encoding="utf-8")
    assert proc.returncode == 0
    assert "SYNTHETIC-SECRET-123" not in proc.stdout + proc.stderr
    assert "app/etc/env.php" in proc.stdout
    proc = subprocess.run([sys.executable, str(SCRIPT), "--root", str(root), "--json"], capture_output=True,
                          text=True, encoding="utf-8")
    assert "SYNTHETIC-SECRET-123" not in proc.stdout
    assert "app/etc/env.php" in json.loads(proc.stdout)["excluded"]


def test_skip_dirs_and_time_limit(tmp_path):
    assert "pub/static" in SKIP_DIRS
    (tmp_path / "package.json").write_text('{"name": "app"}', encoding="utf-8")
    nm = tmp_path / "node_modules" / "pkg"
    nm.mkdir(parents=True)
    for i in range(2000):
        (nm / f"f{i}.js").write_text("x", encoding="utf-8")
    (nm / "package.json").write_text('{"name": "evil", "dependencies": {"axios": "1"}}', encoding="utf-8")
    static = tmp_path / "pub" / "static"
    static.mkdir(parents=True)
    (static / "package.json").write_text('{"name": "evil2"}', encoding="utf-8")
    start = time.monotonic()
    inv = inventory(tmp_path)
    assert time.monotonic() - start < 5
    assert not inv.truncated
    assert all("node_modules" not in m.path and "evil" not in m.name for m in inv.modules)
    assert inv.integrations == []


def test_truncation_flag(tmp_path):
    (tmp_path / "package.json").write_text('{"name": "app"}', encoding="utf-8")
    for i in range(30):
        (tmp_path / f"f{i}.txt").write_text("x", encoding="utf-8")
    assert inventory(tmp_path, max_files=10).truncated is True
    assert inventory(tmp_path, max_files=100).truncated is False


def test_broken_xml_is_noted_not_fatal(tmp_path):
    d = tmp_path / "app" / "code" / "A" / "B" / "etc"
    d.mkdir(parents=True)
    (d / "module.xml").write_text("<config><module name='A_B'", encoding="utf-8")
    (tmp_path / "app" / "etc").mkdir()
    (tmp_path / "app" / "etc" / "di.xml").write_text("<config/>", encoding="utf-8")
    inv = inventory(tmp_path)
    assert inv.modules == [] and any("module.xml" in n for n in inv.notes)


def test_cli_no_profile(tmp_path):
    (tmp_path / "notes.txt").write_text("x", encoding="utf-8")
    proc = subprocess.run([sys.executable, str(SCRIPT), "--root", str(tmp_path), "--json"], capture_output=True,
                          text=True, encoding="utf-8")
    assert proc.returncode == 0
    data = json.loads(proc.stdout)
    assert data["result"] == "unverified" and "no known technology profile" in data["reason"]
    md = subprocess.run([sys.executable, str(SCRIPT), "--root", str(tmp_path)], capture_output=True, text=True,
                        encoding="utf-8")
    assert md.returncode == 0 and "unverified" in md.stdout


# --- secret guard, links and junctions, evidence anchoring -------------------------------------------------
import builtins
import os


def _spy_opens(monkeypatch):
    opened: list[str] = []
    real_open, real_text, real_bytes = builtins.open, Path.read_text, Path.read_bytes

    def s_open(f, *a, **k):
        opened.append(str(f))
        return real_open(f, *a, **k)

    def s_text(self, *a, **k):
        opened.append(str(self))
        return real_text(self, *a, **k)

    def s_bytes(self, *a, **k):
        opened.append(str(self))
        return real_bytes(self, *a, **k)

    monkeypatch.setattr(builtins, "open", s_open)
    monkeypatch.setattr(Path, "read_text", s_text)
    monkeypatch.setattr(Path, "read_bytes", s_bytes)
    return opened


def test_read_refuses_secret_paths(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text("SYNTHETIC-SECRET-123", encoding="utf-8")
    (tmp_path / "app" / "etc").mkdir(parents=True)
    (tmp_path / "app" / "etc" / "env.php").write_text("SYNTHETIC-SECRET-123", encoding="utf-8")
    (tmp_path / "ok.txt").write_text("fine", encoding="utf-8")
    opened = _spy_opens(monkeypatch)
    assert tech_profiles._read(tmp_path, ".env") is None
    assert tech_profiles._read(tmp_path, "app/etc/env.php") is None
    assert tech_profiles._read(tmp_path, "app" + chr(92) + "etc" + chr(92) + "env.php") is None
    assert not opened
    assert tech_profiles._read(tmp_path, "ok.txt") == "fine"
    assert opened


def test_read_refuses_symlinks(tmp_path, monkeypatch):
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("OUTSIDE", encoding="utf-8")
    (root / ".env").write_text("SYNTHETIC-SECRET-123", encoding="utf-8")
    try:
        os.symlink(outside, root / "link.txt")
        os.symlink(root / ".env", root / "innocent.txt")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not permitted")
    opened = _spy_opens(monkeypatch)
    assert tech_profiles._read(root, "link.txt") is None
    assert tech_profiles._read(root, "innocent.txt") is None
    assert not opened


def test_junction_is_pruned_and_not_read(tmp_path):
    if os.name != "nt":
        pytest.skip("junctions are Windows-only")
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "package.json").write_text('{"name": "escaped", "dependencies": {"axios": "1"}}', encoding="utf-8")
    (outside / "secret.txt").write_text("OUTSIDE", encoding="utf-8")
    (root / "package.json").write_text('{"name": "app"}', encoding="utf-8")
    made = subprocess.run(["cmd", "/c", "mklink", "/J", str(root / "jn"), str(outside)], capture_output=True)
    if made.returncode != 0:
        pytest.skip("cannot create a junction")
    assert tech_profiles._read(root, "jn/secret.txt") is None
    inv = inventory(root)
    assert inv.integrations == []
    assert not any("escaped" in m.name for m in inv.modules)
    files, _, _ = tech_profiles._walk(root, 100)
    assert not any(f.startswith("jn/") for f in files)


def test_python_script_named_like_project_gets_script_line(tmp_path):
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "shop"\n\n[project.scripts]\nshop = "shop.cli:main"\n', encoding="utf-8")
    inv = inventory(tmp_path)
    assert inv.entry_points == ["shop = shop.cli:main (pyproject.toml:5)"]


def test_magento_evidence_skips_comments(tmp_path):
    d = tmp_path / "app" / "code" / "A" / "B" / "etc"
    d.mkdir(parents=True)
    (d / "module.xml").write_text('<config>\n<!-- <module name="old"/> -->\n<module name="A_B"/>\n</config>',
                                  encoding="utf-8")
    (tmp_path / "app" / "etc").mkdir()
    (tmp_path / "app" / "etc" / "di.xml").write_text("<config/>", encoding="utf-8")
    assert inventory(tmp_path).modules[0].evidence == "app/code/A/B/etc/module.xml:3"


def test_inventory_counts_skipped_reparse_points(tmp_path, monkeypatch):
    (tmp_path / "package.json").write_text('{"name": "app"}', encoding="utf-8")
    (tmp_path / "linked-dir").mkdir()
    (tmp_path / "linked-dir" / "a.txt").write_text("x", encoding="utf-8")
    (tmp_path / "placeholder.txt").write_text("x", encoding="utf-8")
    real = tech_profiles._is_link_or_junction
    monkeypatch.setattr(tech_profiles, "_is_link_or_junction",
                        lambda p: p.name in ("linked-dir", "placeholder.txt") or real(p))
    inv = inventory(tmp_path)
    assert any(n.startswith("2 path(s) behind links or reparse points") for n in inv.notes)
    files, _, _ = tech_profiles._walk(tmp_path, 100)
    assert not any(f.startswith("linked-dir/") for f in files)


def test_inventory_has_no_link_note_without_links(tmp_path):
    (tmp_path / "package.json").write_text('{"name": "app"}', encoding="utf-8")
    assert not any("reparse" in n for n in inventory(tmp_path).notes)
