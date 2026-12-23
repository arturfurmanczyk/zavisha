"""proto.py source, debrief, shots and debrief-check: the record of a demo survives the prototype branch and holds
only what the notes say."""
import importlib.util
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
import yaml

from zavisha_core.results import CheckStatus

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "plugins" / "prototype" / "scripts"
TEMPLATES = REPO / "plugins" / "prototype" / "templates"
NOW = datetime(2026, 12, 23, tzinfo=timezone.utc)
NOTES = "The buyer opened the cart and looked for the delivery date.\nShe said: we never pay before shipping.\n"
MAP = """screens:
  - {id: start, name: Start, purpose: Entry, source: docs/story.md, assumption: false}
  - {id: cart, name: Cart, purpose: Review the order, source: null, assumption: true}
  - {id: export, name: Export, purpose: Download orders, source: null, assumption: true}
"""

_spec = importlib.util.spec_from_file_location("proto_debrief", SCRIPTS / "proto_debrief.py")
pd = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pd)


@pytest.fixture(autouse=True)
def _secrets(tmp_path_factory, monkeypatch):
    monkeypatch.setenv("ZAVISHA_SECRETS_DIR", str(tmp_path_factory.mktemp("secrets")))


def git(root, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=root,
                          capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """change/orders checked out, the prototype committed on proto/orders (built once, git is slow on Windows)."""
    root = tmp_path_factory.mktemp("built") / "project"
    root.mkdir()
    git(root, "init", "-q", "-b", "change/orders")
    git(root, "commit", "-q", "--allow-empty", "-m", "start")
    git(root, "switch", "-q", "-c", "proto/orders")
    shutil.copytree(TEMPLATES / "app", root / "prototype" / "app")
    index = root / "prototype" / "app" / "index.html"
    html = index.read_text(encoding="utf-8")
    index.write_text(html.replace('<template data-screen="not-found"',
                                  '<template data-screen="cart" data-title="Cart"><h1>Cart</h1></template>\n'
                                  '<template data-screen="not-found"', 1), encoding="utf-8")
    (root / "prototype" / "screens.yml").write_text(MAP, encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "prototype")
    git(root, "switch", "-q", "change/orders")
    return root


@pytest.fixture
def project(built, tmp_path):
    return Path(shutil.copytree(built, tmp_path / "project"))


@pytest.fixture
def record(project):
    source_id, _ = pd.import_notes(NOTES, project, NOW)
    return pd.new_record(project, source_id, "proto/orders", TEMPLATES / "findings.md", NOW)


GOOD = [("DF-01", "observed", "cart", "Looked for a delivery date", 'S-001#page-1 "looked for the delivery date"'),
        ("DF-02", "client-said", "cart", "Payment comes after shipping", 'S-001#page-1 "we never pay before shipping"'),
        ("DF-03", "open-question", "export", "Is the export needed?", "")]
RESULTS = {"cart": ("confirmed", "DF-01"), "export": ("open", "DF-03")}


def fill(record, findings=GOOD, results=RESULTS, shots=("cart", "export")):
    path = record / "findings.md"
    text = path.read_text(encoding="utf-8")
    head = "|----|------|--------|---------|--------|\n"
    text = text.replace(head, head + "".join("| " + " | ".join(f) + " |\n" for f in findings))
    for screen, (result, cited) in results.items():
        text = text.replace(f"| {screen} |  |  |", f"| {screen} | {result} | {cited} |")
    path.write_text(text, encoding="utf-8")
    (record / "screens").mkdir(exist_ok=True)
    for s in shots:
        (record / "screens" / f"{s}.png").write_bytes(b"png")


def statuses(project):
    return {r.check_id.rsplit(".", 1)[-1]: r for r in pd.check_record(project, "S-001")}


def failed(project, name):
    rows = statuses(project)
    assert {k for k, r in rows.items() if r.status is not CheckStatus.PASSED} == {name}, rows
    return rows[name].message


def test_script_header_declares_what_the_core_imports():
    # config.py needs jsonschema; without it `proto.py new` crashed when run with `uv run --script`
    header = (SCRIPTS / "proto.py").read_text(encoding="utf-8").split('"""', 1)[0]
    assert "pyyaml" in header and "jsonschema" in header


def test_notes_are_anonymised_and_registered(project):
    source_id, _ = pd.import_notes(NOTES + "Write to anna.nowak@klient.pl\n", project, NOW)
    text = (project / "sources" / source_id / f"{source_id}.md").read_text(encoding="utf-8")
    assert source_id == "S-001" and "klient.pl" not in text and text.startswith("<!-- page: 1 -->")
    entry = yaml.safe_load((project / "sources" / "manifest.yml").read_text(encoding="utf-8"))["sources"][0]
    assert entry["kind"] == "notes" and entry["files"] == ["S-001/S-001.md"]


def test_notes_respect_privacy_mode_never(project):
    (project / ".zavisha").mkdir()
    (project / ".zavisha" / "config.yml").write_text("privacy:\n  mode: never\n", encoding="utf-8")
    source_id, results = pd.import_notes(NOTES, project, NOW)
    assert source_id is None and results[0].status is CheckStatus.ERROR
    assert not (project / "sources").exists()


def test_register_file_only_from_sources_and_once(project):
    outside = project / "notes.md"
    outside.write_text(NOTES, encoding="utf-8")
    with pytest.raises(ValueError, match="already in sources/"):
        pd.register_file(outside, project, NOW)
    inside = project / "sources" / "demo.md"
    inside.parent.mkdir()
    inside.write_text(NOTES, encoding="utf-8")
    assert pd.register_file(inside, project, NOW) == "S-001"
    assert inside.read_text(encoding="utf-8").startswith("<!-- page: 1 -->")
    with pytest.raises(ValueError, match="already registered as S-001"):
        pd.register_file(inside, project, NOW)


def test_notes_with_time_marks_keep_them(project):
    pd.import_notes("[00:03:12] we never pay before shipping\n", project, NOW)
    assert "page: 1" not in (project / "sources" / "S-001" / "S-001.md").read_text(encoding="utf-8")


def test_record_keeps_the_shown_map_and_commit(project, record):
    assert git(project, "branch", "--show-current") == "change/orders"
    assert (record / "screens.yml").read_text(encoding="utf-8").replace("\r\n", "\n") == MAP
    assert pd.recorded_commit(record) == git(project, "rev-parse", "proto/orders")
    text = (record / "findings.md").read_text(encoding="utf-8")
    assert "| cart |  |  |" in text and "| export |  |  |" in text and "| start |" not in text and "{{" not in text
    with pytest.raises(ValueError, match="already exists"):
        pd.new_record(project, "S-001", "proto/orders", TEMPLATES / "findings.md", NOW)


@pytest.mark.parametrize("ref", ["main", "change/orders", "proto/none", "proto/../x", "--all"])
def test_record_only_from_an_existing_prototype_branch(project, ref):
    pd.import_notes(NOTES, project, NOW)
    with pytest.raises(ValueError):
        pd.new_record(project, "S-001", ref, TEMPLATES / "findings.md", NOW)
    assert not (project / "prototype" / "debrief").exists()


def test_record_needs_a_known_source(project):
    with pytest.raises(ValueError, match="S-009"):
        pd.new_record(project, "S-009", "proto/orders", TEMPLATES / "findings.md", NOW)
    with pytest.raises(ValueError, match="not a source id"):
        pd.record_dir(project, "../x")


def test_a_filled_record_passes_and_survives_the_branch(project, record):
    fill(record)
    git(project, "branch", "-D", "proto/orders")
    assert all(r.status is CheckStatus.PASSED for r in pd.check_record(project, "S-001")), pd.check_record(project, "S-001")


def test_an_empty_record_fails(project, record):
    rows = statuses(project)
    assert rows["findings"].status is CheckStatus.FAILED and rows["assumptions"].status is CheckStatus.FAILED


def test_invented_quote_fails(project, record):
    fill(record, [("DF-01", "client-said", "cart", "Wants invoices", 'S-001#page-1 "please add invoices"'), *GOOD[1:]],
         {**RESULTS, "cart": ("confirmed", "DF-02")})
    assert "not found" in failed(project, "quotes")


@pytest.mark.parametrize("source, words", [("", "verbatim quote"), ("S-001#page-1", "verbatim quote"),
                                           ('S-002 "we never pay before shipping"', "another source")])
def test_a_finding_from_the_demo_needs_a_quote_of_this_source(project, record, source, words):
    fill(record, [(*GOOD[0][:4], source), *GOOD[1:]])
    assert words in failed(project, "quotes")


@pytest.mark.parametrize("results, words", [
    ({"cart": ("confirmed", "DF-01"), "export": ("confirmed", "DF-01")}, "export: 'confirmed' needs"),
    ({"cart": ("confirmed", "DF-01"), "export": ("confirmed", "DF-03")}, "export: 'confirmed' needs"),
    ({"cart": ("yes", "DF-01"), "export": ("open", "DF-03")}, "cart: result 'yes'"),
    ({"cart": ("confirmed", "DF-01")}, "export: result ''"),
])
def test_an_assumption_is_confirmed_only_by_the_demo(project, record, results, words):
    fill(record, results=results)
    assert words in failed(project, "assumptions")


def test_a_removed_assumption_row_is_missed(project, record):
    fill(record)
    path = record / "findings.md"
    path.write_text(path.read_text(encoding="utf-8").replace("| export | open | DF-03 |\n", ""), encoding="utf-8")
    assert "export: no result" in failed(project, "assumptions")


def test_wrong_kind_screen_and_duplicate_id(project, record):
    fill(record, [*GOOD, ("DF-03", "wish", "basket", "x", "")])
    message = failed(project, "findings")
    assert "used twice" in message and "'wish'" in message and "'basket'" in message


def test_missing_picture_and_personal_data(project, record):
    fill(record, shots=("cart",))
    assert "screens/export.png" in failed(project, "screenshots")
    (record / "screens" / "export.png").write_bytes(b"png")
    path = record / "findings.md"
    path.write_text(path.read_text(encoding="utf-8") + "\nCall 600 700 800\n", encoding="utf-8")
    message = failed(project, "personal-data")
    assert "phone: 1" in message and "600" not in message


def test_a_commit_hash_is_not_a_phone_number(project, record):
    fill(record)
    path = record / "findings.md"
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace(pd.recorded_commit(record), "a600700800" + "b" * 30), encoding="utf-8")
    assert statuses(project)["personal-data"].status is CheckStatus.PASSED


def test_browser_lookup():
    env = {"ProgramFiles(x86)": "C:/x86", "ProgramFiles": "C:/pf"}
    hits = [str(p).replace("\\", "/") for p in pd.find_browsers(which=lambda n: None, exists=lambda p: True, env=env)]
    assert hits[0].startswith("C:/pf/Google/Chrome") and any("msedge" in h for h in hits)
    assert pd.find_browsers(which=lambda n: None, exists=lambda p: False, env=env) == []
    assert pd.find_browsers(which=lambda n: "/usr/bin/" + n if n == "chromium" else None, exists=lambda p: False,
                            env={}) == [Path("/usr/bin/chromium")]


def test_shots_export_the_commit_and_refuse_a_screen_the_app_lacks(project, record):
    calls = []

    def fake(cmd, timeout):
        calls.append(cmd)
        out = next(a for a in cmd if a.startswith("--screenshot=")).split("=", 1)[1]
        Path(out).write_bytes(b"png")

    rows = pd.take_shots(project, "S-001", ["cart", "export"], browsers=[Path("edge")], run=fake)
    assert [r.status for r in rows] == [CheckStatus.PASSED, CheckStatus.FAILED]
    assert (record / "screens" / "cart.png").is_file() and not (record / "screens" / "export.png").exists()
    assert len(calls) == 1 and calls[0][-1].startswith("http://127.0.0.1:") and calls[0][-1].endswith("#/cart")
    assert any("MAP * ~NOTFOUND" in a for a in calls[0])
    assert git(project, "branch", "--show-current") == "change/orders"
    with pytest.raises(ValueError, match="basket"):
        pd.take_shots(project, "S-001", ["basket"], browsers=[Path("edge")], run=fake)


def test_shots_fall_back_to_the_next_browser_and_report_when_none_works(project, record):
    used = []

    def fake(cmd, timeout):
        used.append(cmd[0])
        if cmd[0] == "chrome":
            Path(next(a for a in cmd if a.startswith("--screenshot=")).split("=", 1)[1]).write_bytes(b"png")

    rows = pd.take_shots(project, "S-001", ["start", "cart"], browsers=[Path("edge"), Path("chrome")], run=fake)
    assert [r.status for r in rows] == [CheckStatus.PASSED] * 2 and used == ["edge", "chrome", "chrome"]
    rows = pd.take_shots(project, "S-001", ["start", "cart"], browsers=[Path("edge")], run=fake)
    assert [r.status for r in rows] == [CheckStatus.UNVERIFIED] * 2
    rows = pd.take_shots(project, "S-001", ["cart"], browsers=[], run=fake)
    assert rows[0].status is CheckStatus.UNVERIFIED


def test_commands_end_to_end(project):
    def run(*args, data=None):
        return subprocess.run([sys.executable, str(SCRIPTS / "proto.py"), *args, "--root", str(project)],
                              input=data, capture_output=True, timeout=60)

    done = run("source", "-", data=("\ufeff" + NOTES + "Zażółć\n").encode("utf-8"))
    assert done.returncode == 0 and done.stdout.decode("utf-8").split()[-1] == "S-001", done.stderr
    assert run("debrief", "S-001", "--ref", "proto/orders").returncode == 0
    assert run("debrief-check", "S-001").returncode == 1
    assert run("debrief-check", "S-007").returncode == 2
    assert run("source", "-", data=b" ").returncode == 2
