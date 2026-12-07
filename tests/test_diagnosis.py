import json
import subprocess
import sys
from pathlib import Path

from zavisha_core.diagnosis import diagnose, to_json, to_markdown

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "plugins" / "zavisha" / "scripts" / "diagnose.py"


def _git(root, *args):
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


def _init(root):
    root.mkdir(parents=True, exist_ok=True)
    _git(root, "init", "-q")
    _git(root, "config", "user.name", "Test")
    _git(root, "config", "user.email", "test@example.com")


def _commit(root, rel, msg):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(msg, encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", msg)


def test_non_git_directory(tmp_path):
    d = diagnose(tmp_path)
    assert d.is_git is False
    assert d.commits == 0
    assert d.branch is None
    assert to_markdown(d)


def test_detects_docs_and_stack(tmp_path):
    _init(tmp_path)
    (tmp_path / "README.md").write_text("x", encoding="utf-8")
    (tmp_path / "CLAUDE.md").write_text("x", encoding="utf-8")
    (tmp_path / "openspec").mkdir()
    (tmp_path / "pyproject.toml").write_text("", encoding="utf-8")
    _commit(tmp_path, "a.txt", "feat: a")
    d = diagnose(tmp_path)
    assert d.is_git is True
    assert d.docs["readme"] and d.docs["claude_md"] and d.docs["openspec"]
    assert not d.docs["speckit"]
    assert "python" in d.stack
    assert d.commits == 1
    assert d.last_commit and len(d.last_commit) == 10


def test_both_spec_engines_is_risk(tmp_path):
    (tmp_path / ".specify").mkdir()
    (tmp_path / "openspec").mkdir()
    d = diagnose(tmp_path)
    assert any("both Spec Kit and OpenSpec" in r for r in d.risks)


def test_conventional_ratio_and_hot_paths(tmp_path):
    _init(tmp_path)
    for i in range(3):
        _commit(tmp_path, f"src/f{i}.py", f"feat: change {i}")
    _commit(tmp_path, "docs/x.md", "wip")
    d = diagnose(tmp_path)
    assert d.conventional_ratio == 0.75
    assert d.hot_paths[0][0] == "src"
    assert d.hot_paths[0][1] == 3


def test_tools_from_which(tmp_path):
    d = diagnose(tmp_path, which=lambda n: f"/bin/{n}" if n in ("git", "uv") else None)
    assert {k for k, v in d.tools.items() if v} == {"git", "uv"}
    assert set(d.tools) == {"git", "gh", "uv", "node", "npx", "openspec", "specify", "codex", "gemini", "ollama", "jq"}


def test_polish_path(tmp_path):
    root = tmp_path / "Projekt Łódź"
    _init(root)
    (root / "go.mod").write_text("", encoding="utf-8")
    _commit(root, "main.go", "feat: init")
    d = diagnose(root)
    assert d.is_git and d.commits == 1
    assert "go" in d.stack


def test_maturity_and_gaps(tmp_path):
    d = diagnose(tmp_path)
    assert d.maturity == 0
    assert "no tests" in d.risks
    assert len(d.gaps) == 5


def test_dirty(tmp_path):
    _init(tmp_path)
    _commit(tmp_path, "a.txt", "feat: a")
    (tmp_path / "b.txt").write_text("x", encoding="utf-8")
    d = diagnose(tmp_path)
    assert d.dirty is True
    assert "uncommitted changes" in d.risks


def test_cli_json_roundtrip(tmp_path):
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(tmp_path), "--json"],
        capture_output=True, text=True, encoding="utf-8",
    )
    assert proc.returncode == 0
    assert "maturity" in json.loads(proc.stdout)
    assert "maturity" in json.loads(to_json(diagnose(tmp_path)))


def _snapshot(root):
    return sorted(
        (str(p.relative_to(root)), p.stat().st_mtime_ns, p.stat().st_size)
        for p in root.rglob("*") if p.is_file()
    )


def test_diagnose_is_read_only(tmp_path):
    _init(tmp_path)
    _commit(tmp_path, "src/a.py", "feat: a")
    (tmp_path / "untracked.txt").write_text("x", encoding="utf-8")
    before = _snapshot(tmp_path)
    diagnose(tmp_path)
    assert _snapshot(tmp_path) == before


def test_vendor_test_files_ignored(tmp_path):
    pkg = tmp_path / "node_modules" / "pkg"
    pkg.mkdir(parents=True)
    (pkg / "a.test.js").write_text("", encoding="utf-8")
    d = diagnose(tmp_path)
    assert d.tests is False
    assert "no tests" in d.risks


def test_shared_repository(tmp_path):
    _init(tmp_path)
    _commit(tmp_path, "a.txt", "feat: a")
    d = diagnose(tmp_path)
    assert (d.has_remote, d.authors) == (False, 1)
    assert "- Shared: no" in to_markdown(d)
    subprocess.run(["git", "-C", str(tmp_path), "remote", "add", "origin", "https://example.com/x.git"], check=True)
    d = diagnose(tmp_path)
    assert d.has_remote and "- Shared: yes" in to_markdown(d)
