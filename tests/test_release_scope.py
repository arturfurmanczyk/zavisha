import os
import subprocess
from pathlib import Path

import pytest

from zavisha_core import release_scope as scope
from zavisha_core.release_spec import COMMIT_RE, Profile, ReleaseError, TraceRow

SPEC = """## Requirements

### Requirement: Basket total
The shop SHALL show the total.

#### Scenario: Total of two items
- **WHEN** two items are in the basket
- **THEN** the total is shown

#### Scenario: Empty basket
- **WHEN** the basket is empty
- **THEN** zero is shown
"""
MAIN_SPEC = "openspec/specs/basket/spec.md"
REQUIREMENTS = ('<!-- section: requirements -->\n'
                '| ID | Requirement |\n| --- | --- |\n'
                '| REQ-012 | Show the total |\n| NFR-001 | Fast |\n| REQ-0123 | Other |\n')
DEFINITIONS = "knowledge/analysis/requirements/shop.md"


def git(root, *args):
    done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def write(root, path, text="x\n"):
    file = Path(root) / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(text.encode("utf-8"))
    return file


def commit(root, message="change"):
    git(root, "add", "-A")
    git(root, "commit", "-q", "--allow-empty", "-m", message)
    return git(root, "rev-parse", "HEAD")


def profile(*migrations):
    return Profile("main", (), (), (), (), migrations=migrations)


def resolve(root, base, target, *migrations):
    return scope.resolve(root, base, target, profile(*migrations))


@pytest.fixture(autouse=True)
def plain_git(monkeypatch):
    """No setting of the person who runs the tests changes what git does here."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for who in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{who}_NAME", "Test")
        monkeypatch.setenv(f"GIT_{who}_EMAIL", "test@example.com")


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "projekt ze spacją"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    write(root, ".gitignore", "*.log\n")
    write(root, "src/app.py", "print(1)\n")
    write(root, "src/old name.py", "old = 1\n")
    commit(root, "first")
    return root


@pytest.fixture
def base(repo):
    return git(repo, "rev-parse", "HEAD")


# --- resolve_commit and contains ---

def test_a_ref_becomes_the_full_commit(repo, base):
    git(repo, "tag", "-a", "v1", "-m", "annotated")
    for ref in ("HEAD", "main", "v1", base[:10]):
        assert scope.resolve_commit(repo, ref) == base
    assert COMMIT_RE.fullmatch(base)


@pytest.mark.parametrize("ref", ["", "nothing", "-h", "--all", "main..main", "HEAD:src/app.py", "a\0b"])
def test_an_unknown_ref_or_an_option_is_refused(repo, ref):
    with pytest.raises(ReleaseError) as error:
        scope.resolve_commit(repo, ref)
    assert error.value.check_id == "release.target"


def test_an_option_never_reaches_git(tmp_path):
    def run(*args, **kwargs):
        pytest.fail("git was started")

    with pytest.raises(ReleaseError):
        scope.resolve_commit(tmp_path, "--output=x", run=run)


def test_a_folder_without_git_is_refused(tmp_path):
    with pytest.raises(ReleaseError):
        scope.resolve_commit(tmp_path, "HEAD")


@pytest.mark.parametrize("failure", [FileNotFoundError("git"), subprocess.TimeoutExpired("git", 1)])
def test_git_that_cannot_run_is_a_release_error(tmp_path, failure):
    def run(*args, **kwargs):
        raise failure

    with pytest.raises(ReleaseError):
        scope.resolve_commit(tmp_path, "HEAD", run=run)


def test_contains(repo, base):
    git(repo, "checkout", "-q", "-b", "side")
    write(repo, "src/side.py")
    side = commit(repo)
    assert scope.contains(repo, "side", base)
    assert scope.contains(repo, "side", side)
    assert not scope.contains(repo, "main", side)
    with pytest.raises(ReleaseError):
        scope.contains(repo, "nothing", base)


# --- resolve ---

def test_the_first_commit_as_base(repo, base):
    write(repo, "src/app.py", "print(2)\n")
    commit(repo)
    write(repo, "src/more.py")
    target = commit(repo)
    found = resolve(repo, base, "HEAD")
    assert (found.base, found.target, found.commits) == (base, target, 2)
    assert found.files == ("src/app.py", "src/more.py")
    assert found.migrations == found.changes == found.cards == ()


def test_deleted_renamed_and_polish_paths(repo, base):
    (repo / "src/app.py").unlink()
    (repo / "src/old name.py").rename(repo / "src/zażółć gęślą.py")
    commit(repo)
    assert resolve(repo, base, "HEAD").files == ("src/app.py", "src/old name.py", "src/zażółć gęślą.py")


def test_base_equal_to_target_or_not_before_it_is_refused(repo, base):
    with pytest.raises(ReleaseError) as same:
        resolve(repo, base, "HEAD")
    write(repo, "src/more.py")
    commit(repo)
    with pytest.raises(ReleaseError) as backwards:
        resolve(repo, "HEAD", base)
    assert same.value.check_id == backwards.value.check_id == "release.target"


def test_a_merge_commit(repo, base):
    git(repo, "checkout", "-q", "-b", "side")
    write(repo, "src/side.py")
    commit(repo, "side work\n\nBoard-Card: CARD-2")
    git(repo, "checkout", "-q", "main")
    write(repo, "src/main.py")
    commit(repo)
    git(repo, "merge", "-q", "--no-ff", "side", "-m", "merge")
    found = resolve(repo, base, "main")
    assert found.commits == 3
    assert found.files == ("src/main.py", "src/side.py")
    assert found.cards == ("CARD-2",)


def test_cards_of_the_range_are_unique_and_sorted(repo):
    write(repo, "a.py")
    base = commit(repo, "before\n\nBoard-Card: OLD")
    write(repo, "b.py")
    commit(repo, "one\n\nBoard-Card: B-2\nBoard-Card:  A-1  ")
    write(repo, "c.py")
    commit(repo, "two\n\nBoard-Card: B-2\nnot a line Board-Card: C-3\nBoard-Card:\nnext")
    assert resolve(repo, base, "HEAD").cards == ("A-1", "B-2")


@pytest.mark.parametrize("glob, expected", [
    ("db/migrations/*.sql", ("db/migrations/1.sql",)),
    ("db/migrations/**", ("db/migrations/1.sql", "db/migrations/2026/07/2.sql")),
    ("db/**/*.sql", ("db/migrations/1.sql", "db/migrations/2026/07/2.sql")),
    ("**/*.sql", ("db/migrations/1.sql", "db/migrations/2026/07/2.sql", "root.sql")),
    ("*.sql", ("root.sql",)),
    ("db/migrations/?.sql", ("db/migrations/1.sql",)),
    ("DB/**", ()),
])
def test_migrations_match_the_globs(repo, base, glob, expected):
    for path in ("db/migrations/1.sql", "db/migrations/2026/07/2.sql", "root.sql"):
        write(repo, path)
    commit(repo)
    assert resolve(repo, base, "HEAD", glob).migrations == expected


def test_a_file_that_two_globs_match_is_listed_once(repo, base):
    write(repo, "db/1.sql")
    commit(repo)
    assert resolve(repo, base, "HEAD", "db/*", "**/*.sql").migrations == ("db/1.sql",)


def test_change_names(repo, base):
    for path in ("openspec/changes/add-coupon/proposal.md",
                 "openspec/changes/archive/2026-05-01-add-basket/tasks.md",
                 "openspec/changes/archive/2026-05-02-add-coupon/tasks.md",
                 "specs/007-checkout/spec.md",
                 "specs/notes/a.md",
                 ".zavisha/changes/20260501-fix/proposal.md",
                 "openspec/changes/README.md",
                 "docs/openspec/changes/not-one/a.md"):
        write(repo, path)
    commit(repo)
    assert resolve(repo, base, "HEAD").changes == ("007-checkout", "20260501-fix", "add-basket", "add-coupon")


# --- same_code ---

def test_a_clean_tree_is_the_same_code(repo, base):
    assert scope.same_code(repo, base)


def test_a_file_that_was_only_touched_is_the_same(repo, base):
    os.utime(repo / "src/app.py", (1, 1))
    assert scope.same_code(repo, base)


@pytest.mark.parametrize("path", ["knowledge/product.md", ".zavisha/release.yml"])
def test_knowledge_and_state_do_not_count(repo, base, path):
    write(repo, path, "a\n")
    assert scope.same_code(repo, base)          # untracked
    commit(repo)
    assert scope.same_code(repo, base)          # HEAD differs
    write(repo, path, "b\n")
    assert scope.same_code(repo, base)          # changed
    git(repo, "add", "-A")
    assert scope.same_code(repo, base)          # staged


def test_a_changed_staged_or_new_code_file_is_different(repo, base):
    write(repo, "src/app.py", "print(2)\n")
    assert not scope.same_code(repo, base)
    git(repo, "add", "-A")
    assert not scope.same_code(repo, base)
    write(repo, "src/app.py", "print(1)\n")     # only the index differs now
    assert not scope.same_code(repo, base)
    git(repo, "reset", "-q", "--hard")
    write(repo, "src/nowy plik.py")
    assert not scope.same_code(repo, base)


def test_a_deleted_file_is_different(repo, base):
    (repo / "src/app.py").unlink()
    assert not scope.same_code(repo, base)


def test_a_commit_of_code_after_the_target_is_different(repo, base):
    write(repo, "src/more.py")
    commit(repo)
    assert not scope.same_code(repo, base)


def test_an_ignored_file_does_not_count(repo, base):
    write(repo, "debug.log")
    assert scope.same_code(repo, base)


@pytest.mark.parametrize("flag", ["--assume-unchanged", "--skip-worktree"])
def test_a_file_hidden_from_git_status_does_not_pass_as_the_same(repo, base, flag):
    git(repo, "update-index", flag, "src/app.py")
    write(repo, "src/app.py", "print(2)\n")
    assert not scope.same_code(repo, base)


def test_a_detached_head_and_a_worktree(repo, base, tmp_path):
    write(repo, "src/more.py")
    target = commit(repo)
    other = tmp_path / "drzewo robocze ł"
    git(repo, "worktree", "add", "-q", "--detach", str(other), target)
    assert scope.resolve_commit(other, "HEAD") == target
    assert resolve(other, base, "HEAD").files == ("src/more.py",)
    assert scope.same_code(other, target)
    write(other, "src/more.py", "changed\n")
    assert not scope.same_code(other, target)
    assert scope.same_code(repo, target)


# --- trace ---

@pytest.fixture
def shop(repo):
    """A project with OpenSpec, a requirements table and nothing of them released yet."""
    write(repo, ".zavisha/config.yml", "spec_engine: openspec\n")
    write(repo, "openspec/config.yaml", "schema: spec-driven\n")
    write(repo, DEFINITIONS, REQUIREMENTS)
    commit(repo, "set up")
    return repo


def released(root, files: dict):
    before = git(root, "rev-parse", "HEAD")
    for path, text in files.items():
        write(root, path, text)
    commit(root)
    return resolve(root, before, "HEAD")


def rows(root, found):
    return {r.id: r for r in scope.trace(root, found)}


def test_scenarios_of_a_changed_spec(shop):
    found = released(shop, {
        MAIN_SPEC: SPEC,
        "tests/test_basket.py": '# scenario: total-of-two-items\nprose = "the scenario: empty-basket is here"\n'})
    assert scope.trace(shop, found) == [
        TraceRow("total-of-two-items", f"{MAIN_SPEC}:3", ("tests/test_basket.py:1",), "tested"),
        TraceRow("empty-basket", f"{MAIN_SPEC}:3", (), "no-test"),
    ]


def test_tags_count_in_every_kind_of_test_file_but_not_elsewhere(shop):
    found = released(shop, {
        MAIN_SPEC: SPEC,
        "web/basket.spec.ts": "// scenario: total-of-two-items\n",
        "go/basket_test.go": "// [scenario: total-of-two-items]\n",
        "test_ą z spacją.py": '"""scenario: total-of-two-items"""\n',
        "src/app.py": "# scenario: empty-basket\n",
        "node_modules/x/a.test.js": "// scenario: empty-basket\n"})
    got = rows(shop, found)
    assert got["total-of-two-items"].tests == (
        "go/basket_test.go:1", "test_ą z spacją.py:1", "web/basket.spec.ts:1")
    assert got["empty-basket"].state == "no-test"


def test_an_unchanged_spec_gives_no_rows(shop):
    released(shop, {MAIN_SPEC: SPEC})
    assert scope.trace(shop, released(shop, {"src/app.py": "print(3)\n"})) == []


@pytest.mark.parametrize("folder", ["openspec/changes/add-basket", "openspec/changes/archive/2026-05-01-add-basket"])
def test_scenarios_of_a_change_and_of_an_archived_change(shop, folder):
    path = f"{folder}/specs/basket/spec.md"
    found = released(shop, {path: SPEC.replace("## Requirements", "## ADDED Requirements")})
    assert rows(shop, found)["empty-basket"].source == f"{path}:3"


def test_specs_and_tests_are_read_at_the_target(shop):
    found = released(shop, {MAIN_SPEC: SPEC})
    write(shop, "tests/test_new.py", "# scenario: empty-basket\n# REQ-012\n")
    write(shop, MAIN_SPEC, SPEC.replace("Empty basket", "Renamed later"))
    assert set(rows(shop, found)) == {"total-of-two-items", "empty-basket"}
    assert rows(shop, found)["empty-basket"].tests == ()
    commit(shop, "after the release")
    assert rows(shop, found)["empty-basket"].state == "no-test"


def test_requirement_ids_of_changed_spec_change_and_test_files(shop):
    found = released(shop, {
        "openspec/changes/add-basket/proposal.md": "Covers REQ-012 and NFR-001. Not XREQ-700 or REQ-0121x.\n",
        "tests/test_total.py": "def test_total():\n    '''REQ-099'''\n",
        "src/app.py": "# REQ-555\n"})
    assert scope.trace(shop, found) == [
        TraceRow("NFR-001", f"{DEFINITIONS}:5", (), "no-test"),
        TraceRow("REQ-012", f"{DEFINITIONS}:4", (), "no-test"),
        TraceRow("REQ-099", "", ("tests/test_total.py:2",), "unknown-id"),
    ]


def test_an_id_is_matched_as_a_whole_token(shop):
    released(shop, {"tests/test_other.py": "# REQ-0123\n"})
    found = released(shop, {".zavisha/changes/20260501-fix/proposal.md": "REQ-012.\n"})
    assert rows(shop, found)["REQ-012"].tests == ()


def test_unchanged_tests_are_evidence_too(shop):
    released(shop, {"tests/test_total.py": "# REQ-012\n"})
    found = released(shop, {"specs/007-total/notes.md": "REQ-012\n"})
    assert rows(shop, found)["REQ-012"].tests == ("tests/test_total.py:1",)


def test_an_unknown_id_without_a_test_has_no_source(shop):
    found = released(shop, {"openspec/changes/x/proposal.md": "REQ-404\n"})
    assert scope.trace(shop, found) == [TraceRow("REQ-404", "", (), "unknown-id")]


def test_spec_kit(repo):
    write(repo, ".zavisha/config.yml", "spec_engine: speckit\n")
    write(repo, ".specify/memory/constitution.md")
    commit(repo)
    found = released(repo, {"specs/001-basket/spec.md": (
        "## User Scenarios & Testing\n\n### User Story 1 - Basket (FR-001)\n\n"
        "1. **Given** a basket, **When** it is empty, **Then** zero is shown\n\n"
        "## Requirements\n\n### Functional Requirements\n\n- **FR-001**: System MUST show the total\n")})
    got = scope.trace(repo, found)
    assert [(r.source, r.state) for r in got] == [("specs/001-basket/spec.md:11", "no-test")]
    assert got[0].id.startswith("given-a-basket")


def test_nothing_to_trace_is_an_empty_list(repo, base):
    """No config and no spec engine, even when a test names an id."""
    write(repo, "tests/test_total.py", "# REQ-012\n")
    commit(repo)
    assert scope.trace(repo, resolve(repo, base, "HEAD")) == []


def test_an_engine_without_requirements_is_an_empty_list(shop):
    assert scope.trace(shop, released(shop, {"src/app.py": "print(4)\n"})) == []


def test_a_damaged_config_is_a_release_error(shop):
    found = released(shop, {"src/app.py": "print(5)\n"})
    write(shop, ".zavisha/config.yml", "spec_engine: [\n")
    with pytest.raises(ReleaseError) as error:
        scope.trace(shop, found)
    assert error.value.check_id == "release.trace"
