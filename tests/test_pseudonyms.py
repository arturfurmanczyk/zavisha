"""Pseudonym map: stable pseudonyms, secrets outside the project, DPAPI on Windows, quarantine for level full."""
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

from zavisha_core import pseudonyms
from zavisha_core.pseudonyms import PseudonymError, PseudonymMap, project_slug, secrets_dir

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "plugins" / "privacy" / "scripts" / "anonymize.py"
PSEUDO_RE = re.compile(r"^⟦phone:[a-z2-7]{4,}⟧$")


@pytest.fixture
def secrets_base(tmp_path, monkeypatch):
    base = tmp_path / "secrets-home"
    monkeypatch.setenv("ZAVISHA_SECRETS_DIR", str(base))
    return base


def test_pseudonym_format(tmp_path):
    p = PseudonymMap(tmp_path / "s").pseudonym("phone", "600 700 800")
    assert PSEUDO_RE.match(p) and len(p) == len("⟦phone:xxxx⟧")


def test_pseudonym_stable_across_runs(tmp_path):
    d = tmp_path / "s"
    first = PseudonymMap(d)
    a = first.pseudonym("email", "Jan@Example.com")
    b = first.pseudonym("phone", "600-700-800")
    first.save()
    second = PseudonymMap(d)
    second.load()
    assert second.pseudonym("email", "jan@example.com") == a
    assert second.pseudonym("phone", "600700800") == b
    assert a != b


def test_pseudonym_collision_gets_longer(tmp_path, monkeypatch):
    m = PseudonymMap(tmp_path / "s")
    monkeypatch.setattr(pseudonyms, "_digest", lambda key, type_, norm: "abcdefghij")
    p1 = m.pseudonym("person", "Ala")
    p2 = m.pseudonym("person", "Ola")
    assert (p1, p2) == ("⟦person:abcd⟧", "⟦person:abcde⟧")
    assert m.pseudonym("person", "ala") == p1


def test_map_file_never_contains_plain_value_on_windows(tmp_path):
    m = PseudonymMap(tmp_path / "s")
    m.pseudonym("email", "ewa@example.pl")
    m.save()
    data = b"".join(p.read_bytes() for p in (tmp_path / "s").iterdir())
    if sys.platform == "win32":
        assert b"ewa@example.pl" not in data
    else:
        assert all((p.stat().st_mode & 0o777) == 0o600 for p in (tmp_path / "s").iterdir())


def test_corrupt_key_is_an_error_not_a_new_key(tmp_path):
    d = tmp_path / "s"
    m = PseudonymMap(d)
    m.pseudonym("phone", "600700800")
    m.save()
    (d / "key.bin").write_bytes(b"garbage")
    with pytest.raises(PseudonymError, match="key"):
        PseudonymMap(d).pseudonym("phone", "600700800")
    assert (d / "key.bin").read_bytes() == b"garbage"


def test_missing_key_with_existing_map_is_an_error(tmp_path):
    d = tmp_path / "s"
    m = PseudonymMap(d)
    m.pseudonym("phone", "600700800")
    m.save()
    (d / "key.bin").unlink()
    m2 = PseudonymMap(d)
    with pytest.raises(PseudonymError, match="key"):
        m2.load()


def test_corrupt_map_is_an_error(tmp_path):
    d = tmp_path / "s"
    m = PseudonymMap(d)
    m.pseudonym("phone", "600700800")
    m.save()
    (d / "map.bin").write_bytes(b"not a map")
    with pytest.raises(PseudonymError, match="map"):
        PseudonymMap(d).load()


def test_concurrent_maps_merge_on_save(tmp_path):
    d = tmp_path / "s"
    m1, m2 = PseudonymMap(d), PseudonymMap(d)
    m1.load()
    m2.load()
    a = m1.pseudonym("email", "a@example.com")
    b = m2.pseudonym("email", "b@example.com")
    m1.save()
    m2.save()
    m3 = PseudonymMap(d)
    m3.load()
    assert m3.pseudonym("email", "a@example.com") == a and m3.pseudonym("email", "b@example.com") == b
    assert not list(d.glob("*.tmp")) and not (d / "map.lock").exists()


def test_stale_lock_is_taken_over(tmp_path):
    d = tmp_path / "s"
    d.mkdir()
    lock = d / "map.lock"
    lock.write_text("", encoding="utf-8")
    old = time.time() - 3600
    os.utime(lock, (old, old))
    m = PseudonymMap(d)
    m.pseudonym("phone", "600700800")
    m.save()
    assert (d / "map.bin").is_file() and not lock.exists()


def test_fresh_lock_times_out(tmp_path, monkeypatch):
    d = tmp_path / "s"
    d.mkdir()
    (d / "map.lock").write_text("", encoding="utf-8")
    monkeypatch.setattr(pseudonyms, "LOCK_TIMEOUT", 0.2)
    with pytest.raises(PseudonymError, match="lock"):
        PseudonymMap(d).pseudonym("phone", "600700800")


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions")
def test_posix_dirs_private(tmp_path):
    d = tmp_path / "a" / "b" / "s"
    PseudonymMap(d).pseudonym("phone", "600700800")
    assert all((p.stat().st_mode & 0o777) == 0o700 for p in (tmp_path / "a", tmp_path / "a" / "b", d))


def test_project_slug_differs_for_same_named_projects(tmp_path):
    a, b = tmp_path / "x" / "Mój Projekt", tmp_path / "y" / "Mój Projekt"
    a.mkdir(parents=True)
    b.mkdir(parents=True)
    assert project_slug(a).startswith("moj-projekt-") and len(project_slug(a)) == len("moj-projekt-") + 8
    assert project_slug(a) != project_slug(b)


def test_pseudonym_map_outside_repo(tmp_path, secrets_base, monkeypatch):
    root = tmp_path / "proj"
    root.mkdir()
    d = secrets_dir(root)
    assert d == secrets_base / project_slug(root)
    assert not d.resolve().is_relative_to(root.resolve())
    monkeypatch.delenv("ZAVISHA_SECRETS_DIR")
    assert secrets_dir(root) == Path.home() / ".secrets" / "zavisha" / project_slug(root)
    monkeypatch.setenv("ZAVISHA_SECRETS_DIR", str(root / "secrets"))
    with pytest.raises(PseudonymError, match="inside the project"):
        secrets_dir(root)


@pytest.mark.skipif(sys.platform != "win32", reason="DPAPI is Windows-only")
def test_dpapi_roundtrip():
    blob = pseudonyms.dpapi_protect(b"secret \x00 bytes")
    assert blob != b"secret \x00 bytes"
    assert pseudonyms.dpapi_unprotect(blob) == b"secret \x00 bytes"
    with pytest.raises(PseudonymError):
        pseudonyms.dpapi_unprotect(b"not a dpapi blob")


# --- CLI -------------------------------------------------------------------------------------------

def cli(*args, cwd, secrets):
    env = {**os.environ, "ZAVISHA_SECRETS_DIR": str(secrets)}
    env.pop("CLAUDE_PROJECT_DIR", None)
    return subprocess.run(["uv", "run", "--script", str(SCRIPT), *map(str, args)], cwd=cwd, env=env,
                          capture_output=True, text=True, encoding="utf-8")


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "proj"
    (root / "raw").mkdir(parents=True)
    (root / "raw" / "notes.md").write_text("Tel. 600 700 800, mail ewa@example.pl\n", encoding="utf-8")
    return root


def test_cli_rules_masks_and_prints_no_content(project, tmp_path):
    out = project / "sources" / "notes.md"
    r = cli(project / "raw" / "notes.md", "--out", out, "--root", project, cwd=project, secrets=tmp_path / "sec")
    assert r.returncode == 0, r.stdout + r.stderr
    text = out.read_text(encoding="utf-8")
    assert "600 700 800" not in text and "ewa@example.pl" not in text and "⟦email:" in text
    assert "ewa@example.pl" not in r.stdout and "⟦" not in r.stdout and "600 700 800" not in r.stdout
    assert "email 1" in r.stdout and "phone 1" in r.stdout
    assert any((tmp_path / "sec").rglob("map.bin"))


def test_cli_refuses_to_overwrite_input(project, tmp_path):
    src = project / "raw" / "notes.md"
    r = cli(src, "--out", src, "--root", project, cwd=project, secrets=tmp_path / "sec")
    assert r.returncode == 2 and "600 700 800" in src.read_text(encoding="utf-8")


def _config(root, text):
    (root / ".zavisha").mkdir(exist_ok=True)
    (root / ".zavisha" / "config.yml").write_text(text, encoding="utf-8")


@pytest.mark.parametrize("configured,asked", [("rules", "off"), ("full", "rules"), ("full", "off")])
def test_run_refuses_level_weaker_than_project(project, tmp_path, monkeypatch, configured, asked):
    from zavisha_core import anonymize
    monkeypatch.setenv("ZAVISHA_SECRETS_DIR", str(tmp_path / "sec"))
    _config(project, f'privacy:\n  level: "{configured}"\n')
    out = project / "notes" / "notes.md"
    results = anonymize.run(project / "raw" / "notes.md", out, asked, project)
    assert [(r.check_id, r.status.value) for r in results] == [("privacy.level", "error")]
    assert f"'{asked}' is weaker than the project's privacy.level '{configured}'" in results[0].message
    assert not out.exists() and (project / "raw" / "notes.md").is_file()


@pytest.mark.parametrize("configured,asked", [("off", "rules"), ("rules", "rules"), ("off", "off")])
def test_run_accepts_level_as_strong_as_project(project, tmp_path, monkeypatch, configured, asked):
    from zavisha_core import anonymize
    monkeypatch.setenv("ZAVISHA_SECRETS_DIR", str(tmp_path / "sec"))
    _config(project, f'privacy:\n  level: "{configured}"\n')
    out = project / "sources" / "notes.md"
    results = anonymize.run(project / "raw" / "notes.md", out, asked, project)
    assert out.is_file() and not any(r.status.value == "error" for r in results)


def test_run_privacy_mode_never_reads_nothing(project, tmp_path, monkeypatch):
    from zavisha_core import anonymize
    monkeypatch.setenv("ZAVISHA_SECRETS_DIR", str(tmp_path / "sec"))
    _config(project, "privacy:\n  mode: never\n")

    def no_read(*args, **kwargs):
        raise AssertionError("the file must not be read")

    monkeypatch.setattr(anonymize, "apply_level", no_read)
    monkeypatch.setattr(Path, "read_bytes", no_read)
    out = project / "sources" / "notes.md"
    results = anonymize.run(project / "raw" / "notes.md", out, None, project)
    assert [(r.check_id, r.status.value) for r in results] == [("privacy.mode", "error")]
    assert not out.exists()


def test_cli_level_off_copies_unchanged(project, tmp_path):
    _config(project, 'privacy:\n  level: "off"\n')
    out = project / "sources" / "notes.md"
    r = cli(project / "raw" / "notes.md", "--out", out, "--level", "off", "--root", project,
            cwd=project, secrets=tmp_path / "sec")
    assert r.returncode == 2 and "privacy level off" in r.stdout
    assert out.read_text(encoding="utf-8") == (project / "raw" / "notes.md").read_text(encoding="utf-8")


def test_cli_write_failure_is_an_error(project, tmp_path):
    out = project / "sources"
    out.mkdir()
    (out / "notes.md").mkdir()  # a directory where the output file should go
    r = cli(project / "raw" / "notes.md", "--out", out / "notes.md", "--root", project, cwd=project,
            secrets=tmp_path / "sec")
    assert r.returncode == 2 and "Traceback" not in r.stderr and "| error |" in r.stdout


def _ner_unavailable(model_id, allow_download=False):
    from zavisha_core.ner import NerUnavailable, download_hint

    def ner(text):
        raise NerUnavailable("GLiNER2 model is not downloaded", download_hint(model_id))
    return ner


def test_full_level_quarantines(project, tmp_path, monkeypatch):
    """In process with a NER that is unavailable: the CLI would start the real worker, which tests never do."""
    from zavisha_core import anonymize
    monkeypatch.setenv("ZAVISHA_SECRETS_DIR", str(tmp_path / "sec"))
    out = project / "sources" / "notes.md"
    results = anonymize.run(project / "raw" / "notes.md", out, "full", project, ner_factory=_ner_unavailable)
    assert [r.status.value for r in results] == ["failed"] and "--allow-ner-download" in results[0].message
    assert not (project / "raw" / "notes.md").exists()
    assert (project / "raw" / "_quarantine" / "notes.md").is_file()
    assert not out.exists()
    outside = tmp_path / "outside.md"
    outside.write_text("x\n", encoding="utf-8")
    results = anonymize.run(outside, out, "full", project, ner_factory=_ner_unavailable)
    assert results[0].status.value == "failed" and outside.is_file()
    assert (project / "raw" / "_quarantine" / "outside.md").is_file()


def test_cli_full_exit_code_is_1(project, tmp_path, monkeypatch):
    """The script's exit code for an unavailable NER at level full is 1 (NER faked in process)."""
    import importlib.util
    from zavisha_core import anonymize
    monkeypatch.setenv("ZAVISHA_SECRETS_DIR", str(tmp_path / "sec"))
    script = Path(__file__).resolve().parents[1] / "plugins" / "privacy" / "scripts" / "anonymize.py"
    spec = importlib.util.spec_from_file_location("privacy_anonymize_script2", script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "run", lambda src, out, level, root, allow=False: anonymize.run(
        src, out, level, root, allow, ner_factory=_ner_unavailable))
    code = mod.main([str(project / "raw" / "notes.md"), "--out", str(project / "sources" / "notes.md"),
                     "--level", "full", "--root", str(project)])
    assert code == 1
    assert (project / "raw" / "_quarantine" / "notes.md").is_file()


def test_cli_allow_ner_download_flag_reaches_run(project, tmp_path, monkeypatch):
    import importlib.util
    script = Path(__file__).resolve().parents[1] / "plugins" / "privacy" / "scripts" / "anonymize.py"
    spec = importlib.util.spec_from_file_location("privacy_anonymize_script", script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    seen = []
    monkeypatch.setattr(mod, "run", lambda *a, **k: seen.append(a) or [])
    mod.main([str(project / "raw" / "notes.md"), "--out", str(tmp_path / "o.md"), "--root", str(project)])
    mod.main([str(project / "raw" / "notes.md"), "--out", str(tmp_path / "o.md"), "--root", str(project),
              "--allow-ner-download"])
    assert [a[4] for a in seen] == [False, True]


def test_stale_lock_takeover_leaves_no_lock_files(tmp_path):
    d = tmp_path / "s"
    d.mkdir()
    lock = d / "map.lock"
    lock.write_text("", encoding="utf-8")
    old = time.time() - 3600
    os.utime(lock, (old, old))
    m = PseudonymMap(d)
    m.pseudonym("phone", "600700800")
    m.save()
    assert not list(d.glob("map.lock*"))


def test_fresh_lock_renamed_by_mistake_is_given_back(tmp_path):
    d = tmp_path / "s"
    d.mkdir()
    claimed, lock = d / "map.lock.stale-x", d / "map.lock"
    claimed.write_text("", encoding="utf-8")
    pseudonyms._give_back(claimed, lock)
    assert lock.is_file() and not claimed.exists()


@pytest.mark.parametrize("forms", [
    ["22 123 45 67", "(22) 123 45 67", "+48 (22) 123 45 67", "022 123 45 67", "(022) 1234567", "0048 22 123 45 67"],
    ["600 700 800", "0048600700800", "(0048) 600 700 800", "48 600 700 800", "+48600700800", "600.700.800"],
])
def test_phone_forms_share_one_pseudonym(tmp_path, forms):
    m = PseudonymMap(tmp_path / "s")
    assert len({m.pseudonym("phone", f) for f in forms}) == 1


def test_org_and_address_pseudonyms(tmp_path):
    from zavisha_core.pseudonyms import PseudonymMap, normalize
    pmap = PseudonymMap(tmp_path / "s")
    org = pmap.pseudonym("org", "Example Corp")
    assert org.startswith("⟦org:") and pmap.pseudonym("org", "example  corp") == org
    assert pmap.pseudonym("address", "5 Sample Street").startswith("⟦address:")
    assert normalize("org", "Zażółć Corp") == "zazolc corp"
