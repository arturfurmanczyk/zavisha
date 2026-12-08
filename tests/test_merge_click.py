"""R36b: the guard lets a merge into main/master through only right after the user's click on "Merge into main"."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from zavisha_core import merge_click
from zavisha_core.guard import decide
from zavisha_core.merge_click import ANY, CLICKS_FILE, check, find_merges, is_plain, mentions_merge
from test_approval_click import answer, ask, meta, other_tool, queued, typed, typed_list, write_transcript

QUESTION = "Merge zavisha/upgrade into main?"


@pytest.fixture(autouse=True)
def on_branch(monkeypatch):
    """The checked-out branch, as git would report it; tests set `branch["name"]` (None: git cannot tell)."""
    state = {"name": "main"}
    monkeypatch.setattr(merge_click, "current_branch", lambda folder: state["name"])
    return state


def clicked(tmp_path: Path, label: str = "Merge into main (Recommended)", after: list[dict] | None = None,
            labels: tuple[str, ...] | None = None) -> str:
    labels = labels or (label, "Leave the branch")
    return str(write_transcript(tmp_path, [typed("merge it"), ask("toolu_m", QUESTION, labels),
                                           answer("toolu_m", label, QUESTION), *(after or [])]))


def project(tmp_path: Path) -> Path:
    root = tmp_path / "proj"
    root.mkdir(exist_ok=True)
    return root


def used(root: Path) -> list[dict]:
    path = root / CLICKS_FILE
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def run(command: str, transcript: str | None, root: Path):
    return check(command, transcript, root, root)


# --- the brief's cases --------------------------------------------------------


@pytest.mark.parametrize("command", ["git merge zavisha/upgrade", "git push origin main", "gh pr merge 12 --squash"])
def test_blocked_without_a_click(tmp_path, command):
    root = project(tmp_path)
    t = str(write_transcript(tmp_path, [typed("please merge it into main"), *other_tool("toolu_2")]))
    d = run(command, t, root)
    assert d.block and not d.allow
    assert "Merge into main" in d.reason and "command to type" in d.reason
    assert used(root) == []


@pytest.mark.parametrize("command", ["git merge zavisha/upgrade", "git push origin main", "gh pr merge 12 --squash",
                                     "git push origin HEAD:main"])
def test_allowed_right_after_the_click(tmp_path, command):
    root = project(tmp_path)
    d = run(command, clicked(tmp_path), root)
    assert d.allow and not d.block
    rows = used(root)
    assert len(rows) == 1 and rows[0]["tool_use_id"] == "toolu_m" and rows[0]["target"] == "main"
    assert rows[0]["command"] == command and rows[0]["time"]


@pytest.mark.parametrize("label", ["Merge into main", "Scal do main", "Scal do main (zalecane)", "Merge into main: zavisha/upgrade"])
def test_english_and_polish_labels(tmp_path, label):
    root = project(tmp_path)
    assert run("git merge zavisha/upgrade", clicked(tmp_path, label), root).allow


def test_the_click_is_used_once(tmp_path):
    root = project(tmp_path)
    t = clicked(tmp_path)
    assert run("git merge zavisha/upgrade", t, root).allow
    second = run("git push origin main", t, root)
    assert second.block and "already used" in second.reason
    assert len(used(root)) == 1


def test_same_click_in_parallel_calls_allows_only_one(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    root = project(tmp_path)
    t = clicked(tmp_path)
    with ThreadPoolExecutor(max_workers=8) as pool:
        decisions = list(pool.map(lambda _: run("git merge zavisha/upgrade", t, root), range(8)))
    assert sum(d.allow for d in decisions) == 1


@pytest.mark.parametrize("message", [typed("wait"), typed_list("no, stop"), queued("do not merge")])
def test_a_typed_message_after_the_click_blocks(tmp_path, message):
    root = project(tmp_path)
    d = run("git merge zavisha/upgrade", clicked(tmp_path, after=[*other_tool("toolu_2"), message]), root)
    assert d.block and not d.allow
    assert used(root) == []


@pytest.mark.parametrize("name", ["Write", "Edit"])
def test_a_file_edit_after_the_click_blocks(tmp_path, name):
    root = project(tmp_path)
    assert run("git merge zavisha/upgrade", clicked(tmp_path, after=other_tool("toolu_2", name)), root).block


def test_other_tools_after_the_click_do_not_matter(tmp_path):
    root = project(tmp_path)
    t = clicked(tmp_path, after=[*other_tool("toolu_2", "Bash"), meta(), *other_tool("toolu_3", "Read")])
    assert run("git merge zavisha/upgrade", t, root).allow


@pytest.mark.parametrize("command", [
    "git switch main && git merge zavisha/upgrade", "git merge zavisha/upgrade; git push origin main",
    "git merge zavisha/upgrade || echo failed", "git push origin main | tee log", "git push origin main > out.txt",
    "git merge $(git branch --show-current)", "git merge $branch", "git merge `echo x`", "git merge x\necho hi",
    "cd ../other && git merge zavisha/upgrade", "& git push origin main",
])
def test_a_chained_command_blocks(tmp_path, command):
    root = project(tmp_path)
    d = run(command, clicked(tmp_path), root)
    assert d.block and not d.allow
    assert used(root) == []


def test_a_click_on_approve_does_not_allow_a_merge(tmp_path):
    root = project(tmp_path)
    t = str(write_transcript(tmp_path, [ask("toolu_a", "Approve knowledge/product.md?", ("Approve knowledge/product.md",)),
                                        answer("toolu_a", "Approve knowledge/product.md", "Approve knowledge/product.md?")]))
    d = run("git merge zavisha/upgrade", t, root)
    assert d.block and not d.allow
    assert used(root) == []


@pytest.mark.parametrize("label", ["Leave the branch", "Merge into maintenance", "Merge into", "merge into main",
                                   "Merge into mainline", "Merge into main/x"])
def test_other_or_lookalike_labels_do_not_allow(tmp_path, label):
    root = project(tmp_path)
    assert run("git merge zavisha/upgrade", clicked(tmp_path, label), root).block


def test_free_text_equal_to_the_merge_label_does_not_count(tmp_path):
    root = project(tmp_path)
    t = str(write_transcript(tmp_path, [ask("toolu_m", QUESTION, ("Leave the branch",)),
                                        answer("toolu_m", "Merge into main", QUESTION)]))
    assert run("git merge zavisha/upgrade", t, root).block


@pytest.mark.parametrize("command", ["gh pr merge 12 --squash", "gh pr merge", "gh -R me/repo pr merge 3", "gh.exe pr merge 4 --merge"])
def test_gh_pr_merge_is_matched(command):
    assert find_merges(command, Path(".")) == [merge_click.Merge("gh", ANY)]


@pytest.mark.parametrize("command", ["git push origin HEAD:main", "git push origin main", "git push -f origin x:refs/heads/main",
                                     "git push origin +HEAD:main", "git push --set-upstream origin main", "git push origin :main",
                                     "git push --delete origin main", 'git push "origin" "HEAD:main"'])
def test_git_push_to_main_is_matched(on_branch, command):
    on_branch["name"] = "feature/x"
    merges = find_merges(command, Path("."))
    assert [m.targets for m in merges] == [frozenset({"main"})], command


def test_git_merge_on_a_feature_branch_is_not_matched(tmp_path, on_branch):
    on_branch["name"] = "zavisha/upgrade"
    root = project(tmp_path)
    assert find_merges("git merge main", root) == []
    assert run("git merge main", None, root) is None
    assert not decide({"tool_name": "Bash", "cwd": str(root), "tool_input": {"command": "git merge main"}}, root).block


def test_a_merge_to_master_after_a_main_click_is_blocked(tmp_path, on_branch):
    root = project(tmp_path)
    t = clicked(tmp_path)
    d = run("git push origin master", t, root)
    assert d.block and "Merge into master" in d.reason
    on_branch["name"] = "master"
    assert run("git merge zavisha/upgrade", t, root).block
    assert used(root) == []
    # and the other way round
    t2 = clicked(tmp_path, "Merge into master")
    assert run("git push origin main", t2, root).block
    assert run("git merge zavisha/upgrade", t2, root).allow


def assert_unchecked(d) -> None:
    assert d.block and not d.allow
    assert "could not be checked" in d.reason and "command to type" in d.reason


def test_every_transcript_error_blocks(tmp_path):
    root = project(tmp_path)
    command = "git merge zavisha/upgrade"
    assert_unchecked(run(command, None, root))
    assert_unchecked(run(command, "", root))
    assert_unchecked(run(command, str(tmp_path / "missing.jsonl"), root))
    corrupt = Path(clicked(tmp_path))
    corrupt.write_bytes(corrupt.read_bytes() + b"{not json\n")
    assert_unchecked(run(command, str(corrupt), root))
    bad_bytes = tmp_path / "bad.jsonl"
    bad_bytes.write_bytes(b"\xff\xfe\n")
    assert_unchecked(run(command, str(bad_bytes), root))
    no_message = clicked(tmp_path, after=[{"type": "user", "content": "odd"}])
    assert_unchecked(run(command, no_message, root))
    not_object = Path(clicked(tmp_path))
    not_object.write_bytes(not_object.read_bytes() + b"[1, 2]\n")
    assert_unchecked(run(command, str(not_object), root))
    folder = tmp_path / "a-folder.jsonl"
    folder.mkdir()
    assert_unchecked(run(command, str(folder), root))
    assert used(root) == []


def test_a_broken_used_clicks_file_blocks(tmp_path):
    root = project(tmp_path)
    (root / CLICKS_FILE).parent.mkdir(parents=True)
    (root / CLICKS_FILE).write_text("garbage\n", encoding="utf-8")
    assert_unchecked(run("git merge zavisha/upgrade", clicked(tmp_path), root))


def test_an_internal_error_blocks_a_merge(tmp_path, monkeypatch):
    root = project(tmp_path)

    def boom(*_a, **_k):
        raise RuntimeError("boom")

    monkeypatch.setattr(merge_click, "latest_click", boom)
    assert_unchecked(run("git merge zavisha/upgrade", clicked(tmp_path), root))
    monkeypatch.setattr(merge_click, "find_merges", boom)
    assert_unchecked(run("git push origin main", clicked(tmp_path), root))
    assert run("ls -la", clicked(tmp_path), root) is None


# --- what is and is not a merge -------------------------------------------------


@pytest.mark.parametrize("command", [
    "git pull", "git pull origin main", "git status", "git switch main", "git merge-base main HEAD", "git log main",
    "git push origin feature/x", "git push -u origin zavisha/upgrade", "git push origin main:feature/x", "git fetch origin main",
    "gh pr create --base main", "gh pr view 12", "git commit -m 'feat(guard): merge only after a click'", "git merge --abort",
    "git diff main...HEAD", "echo merge into main",
])
def test_not_a_merge(command, on_branch):
    on_branch["name"] = "main" if "pull" in command or "abort" in command else "feature/x"
    assert find_merges(command, Path(".")) == [], command


@pytest.mark.parametrize("command", ["git push", "git push origin", "git push origin HEAD", "git push -u origin"])
def test_a_bare_push_on_main_is_a_merge_and_on_a_feature_branch_is_not(command, on_branch):
    assert [m.targets for m in find_merges(command, Path("."))] == [frozenset({"main"})]
    on_branch["name"] = "feature/x"
    assert find_merges(command, Path(".")) == []


def test_unknown_branch_counts_as_a_merge_and_either_click_fits(tmp_path, on_branch):
    on_branch["name"] = None
    root = project(tmp_path)
    assert [m.targets for m in find_merges("git merge x", root)] == [ANY]
    assert run("git merge x", clicked(tmp_path, "Merge into master"), root).allow


@pytest.mark.parametrize("command", ["git push --all origin", "git push --mirror", "GIT PUSH ORIGIN MAIN", "git.exe push origin main",
                                     "C:/Program Files/Git/cmd/git.exe merge x", "git -C ../repo merge x", "git -c core.x=1 push origin main",
                                     "git --git-dir=../r/.git merge x", "bash -c 'git push origin main'",
                                     "powershell -Command \"git push origin master\""])
def test_conservative_matches(command):
    assert find_merges(command, Path(".")), command


def test_git_dir_option_makes_the_branch_unknown(on_branch):
    on_branch["name"] = "feature/x"
    assert [m.targets for m in find_merges("git --git-dir=../r/.git merge x", Path("."))] == [ANY]
    assert find_merges("git merge x", Path(".")) == []


def test_cd_before_the_merge_makes_the_branch_unknown(on_branch):
    on_branch["name"] = "feature/x"
    assert [m.targets for m in find_merges("cd ../main-repo; git merge x", Path("."))] == [ANY]


def test_is_plain():
    assert is_plain("git merge zavisha/upgrade")
    assert is_plain('git push origin "HEAD:main"')
    for c in ("git merge a && x", "git merge a\u201d", "git merge a\tb", "git merge (x)", "git merge $x"):
        assert not is_plain(c), c


def test_mentions_merge():
    assert mentions_merge('{"command": "git push origin main"}')
    assert mentions_merge("GH pr merge 3")
    assert not mentions_merge("git status")


# --- wired into the guard --------------------------------------------------------


@pytest.mark.parametrize("tool", ["Bash", "PowerShell"])
def test_guard_blocks_and_allows_through_the_click(tmp_path, tool):
    root = project(tmp_path)
    hook = {"tool_name": tool, "cwd": str(root), "tool_input": {"command": "git push origin main"}}
    assert decide({**hook, "transcript_path": str(write_transcript(tmp_path, [typed("merge")]))}, root).block
    d = decide({**hook, "transcript_path": clicked(tmp_path)}, root)
    assert d.allow and not d.block
    assert len(used(root)) == 1


def test_guard_approval_route_is_unchanged_by_a_merge_click(tmp_path):
    root = project(tmp_path)
    (root / "knowledge").mkdir()
    (root / "knowledge" / "product.md").write_text("x\n", encoding="utf-8")
    command = f'uv run --script "C:/p/scripts/approve.py" "{root / "knowledge" / "product.md"}" --by "Ann"'
    d = decide({"tool_name": "Bash", "transcript_path": clicked(tmp_path), "tool_input": {"command": command}}, root)
    assert d.block and "Approve" in d.reason


def test_real_git_branch_detection(tmp_path, monkeypatch):
    git = shutil.which("git")
    if git is None:
        pytest.skip("git is not installed")
    monkeypatch.undo()  # the real current_branch
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run([git, "init", "-q", "-b", "main", str(repo)], check=True)
    subprocess.run([git, "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x"],
                   check=True)
    assert merge_click.current_branch(repo) == "main"
    assert find_merges("git merge x", repo)
    subprocess.run([git, "-C", str(repo), "switch", "-q", "-c", "feature/x"], check=True)
    assert find_merges("git merge x", repo) == []
    assert merge_click.current_branch(tmp_path / "not-a-repo") is None


def test_hook_fails_closed_for_a_merge_when_decide_raises_or_input_is_broken(monkeypatch):
    import importlib.util
    import io
    import sys

    hook = Path(__file__).resolve().parents[1] / "plugins" / "zavisha" / "scripts" / "guard_hook.py"
    spec = importlib.util.spec_from_file_location("guard_hook_merge_test", hook)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    def boom(*_a, **_k):
        raise RuntimeError("boom")

    def feed(data: bytes) -> None:
        monkeypatch.setattr(sys, "stdin", type("S", (), {"buffer": io.BytesIO(data)})())

    monkeypatch.setattr(mod, "decide", boom)
    for command, expected in (("git push origin main", 2), ("gh pr merge 3", 2), ("ls", 0)):
        feed(json.dumps({"tool_name": "Bash", "tool_input": {"command": command}}).encode())
        assert mod.main() == expected, command
    for broken, expected in ((b'{"tool_input": {"command": "git merge x"', 2), (b'{"tool_input": {"command": "ls"', 0)):
        feed(broken)
        assert mod.main() == expected, broken
