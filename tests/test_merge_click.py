"""R36b and ruling R44: a git or gh command that may change main/master is blocked unless it is clearly safe; right
after the user's click on "Merge into main" only a short allow-list of plain shapes runs."""
from __future__ import annotations

import json
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from zavisha_core import merge_click
from zavisha_core.guard import decide
from zavisha_core.merge_click import ANY, CLICKS_FILE, allowed_shape, check, find_touches, is_plain, mentions_merge
from test_approval_click import answer, ask, meta, other_tool, queued, typed, typed_list, write_transcript

QUESTION = "Merge zavisha/upgrade into main?"
GIT = shutil.which("git")
needs_git = pytest.mark.skipif(GIT is None, reason="git is not installed")


@pytest.fixture
def on_branch(monkeypatch):
    """Opt-in fake of the checked-out branch; tests set `on_branch["name"]` (None: git cannot tell)."""
    state = {"name": "main"}
    monkeypatch.setattr(merge_click, "current_branch", lambda folder: state["name"])
    return state


def _git(repo: Path, *args: str) -> None:
    subprocess.run([GIT, "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True,
                   capture_output=True)


@pytest.fixture
def repo(tmp_path) -> Path:
    """A real repository on branch `feature`, with `main` checked out in a worktree at "<tmp>/space dir"."""
    if GIT is None:
        pytest.skip("git is not installed")
    r = tmp_path / "repo"
    r.mkdir()
    subprocess.run([GIT, "init", "-q", "-b", "main", str(r)], check=True)
    _git(r, "commit", "-q", "--allow-empty", "-m", "x")
    _git(r, "switch", "-q", "-c", "feature")
    _git(r, "worktree", "add", "-q", str(tmp_path / "space dir"), "main")
    return r


def clicked(tmp_path: Path, label: str = "Merge into main (Recommended)", after: list[dict] | None = None) -> str:
    labels = (label, "Leave the branch")
    return str(write_transcript(tmp_path, [typed("merge it"), ask("toolu_m", QUESTION, labels),
                                           answer("toolu_m", label, QUESTION), *(after or [])]))


def no_click(tmp_path: Path) -> str:
    return str(write_transcript(tmp_path, [typed("please merge it into main"), *other_tool("toolu_2")]))


def project(tmp_path: Path) -> Path:
    root = tmp_path / "proj"
    root.mkdir(exist_ok=True)
    return root


def used(root: Path) -> list[dict]:
    path = root / CLICKS_FILE
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def run(command: str, transcript: str | None, root: Path, tool: str = "Bash", cwd: Path | None = None):
    return check(command, transcript, root, cwd or root, tool)


# --- review probes on a real repository (feature checked out, main in a worktree) ------------------------------

TOUCHING_ON_FEATURE = [
    # C1: a branch switch before a merge or push
    "git checkout main && git merge feature", "git switch main; git merge feature", "git checkout main && git push",
    "git checkout main && git push origin", "git switch main\ngit merge feature", "git worktree add ../w main && git merge x",
    "gh pr checkout 3 && git merge feature", "cd ../other && git merge feature", "Set-Location ..; git merge feature",
    "pushd ../x; git push",
    # I2: quoted -C values; -C, --git-dir and --work-tree make the branch unknown
    'git -C "../space dir" merge feature', "git -C ../nodir merge feature", "git --git-dir=../r/.git merge x",
    "git --work-tree ../w merge x",
    # I3
    "git -c alias.m=merge m feature", "git -c alias.p=push p origin main", "GIT_DIR=/other/.git git merge feature",
    "$env:GIT_DIR='x'; git merge feature", "export GIT_WORK_TREE=/x; git merge feature", "git fetch . feature:main",
    "git fetch origin +feature:refs/heads/master", "git branch -f main feature", "git branch -M master",
    "git update-ref refs/heads/main feature", "gh api -X PUT repos/o/r/pulls/1/merge",
    "gh api graphql -f query=mutation{mergePullRequest}", "git reset --hard main", "git rebase main", "git cherry-pick main",
    "git merge main", "git pull origin main", "git revert main", "git am --onto main x",
    # M6 and wrappers
    "git.cmd push origin main", "git.bat push origin main", '& "C:/Program Files/Git/cmd/git.exe" push origin main',
    "Start-Process git -ArgumentList 'push','origin','main'", "bash -c 'git push origin main'",
    "powershell -Command \"git push origin master\"", "cmd /c git push origin main", "sudo git push origin main",
    "env X=1 git merge main", "wsl git push origin main",
    # pushes and the PR merge
    "gh pr merge 10 --squash --delete-branch", "gh -R me/repo pr merge 3", "git push origin +HEAD:main",
    "git push --force origin main", "git push origin feature:refs/heads/master", "git push origin :main",
    "git push --delete origin main", "git push --all origin", "git push --mirror", "git push origin HEAD:main",
    # unknown subcommands and unbalanced quoting
    "git flow release finish", "git m feature", 'git merge "unbalanced',
]
SAFE_ON_FEATURE = [
    "git push origin feature", "git push", "git push -u origin feature", "git merge other", "git pull",
    "git pull . other", "git reset --hard HEAD~1", "git rebase origin/main", "git merge origin/main", "git log main",
    "git diff main...feature", "git status", "git fetch origin", "git fetch origin main", "git show main:README.md",
    "git branch", "git branch -d old", "git checkout -- file.txt", "git switch -c new",
    "git commit -m 'note: git push origin main later'", 'rg "gh pr merge" docs', "echo merge into main",
    "gh pr create --base main", "gh pr view 12", "git worktree list", "git merge-base main HEAD", "git stash",
    "Start-Process git -ArgumentList 'merge','other'", "git --version", "git",
]


@needs_git
@pytest.mark.parametrize("command", TOUCHING_ON_FEATURE)
@pytest.mark.parametrize("tool", ["Bash", "PowerShell"])
def test_probe_touches_the_default_branch_and_blocks_without_a_click(repo, tmp_path, command, tool):
    if tool == "PowerShell" and "\\" in command:
        pytest.skip("Bash only")
    d = run(command, no_click(tmp_path), repo, tool)
    assert d is not None and d.block and not d.allow, (tool, command)
    assert "command to type" in d.reason


@needs_git
@pytest.mark.parametrize("command", SAFE_ON_FEATURE)
def test_reads_and_feature_branch_work_stay_allowed(repo, tmp_path, command):
    for tool in ("Bash", "PowerShell"):
        assert run(command, no_click(tmp_path), repo, tool) is None, (tool, command)
        assert not decide({"tool_name": tool, "cwd": str(repo), "tool_input": {"command": command}}, repo).block


@needs_git
@pytest.mark.parametrize("command", ["git pull . feature", "git pull origin feature", "git push origin feature",
                                     "git reset --hard feature", "git merge --continue", "git push", "git rebase x",
                                     "git merge feature", "git cherry-pick abc", "git am p.patch", "git revert HEAD"])
def test_ref_changing_verbs_on_main_touch_it(repo, tmp_path, command):
    main_tree = tmp_path / "space dir"
    d = run(command, no_click(tmp_path), main_tree, cwd=main_tree)
    assert d is not None and d.block, command


@needs_git
@pytest.mark.parametrize("command", ["git pull", "git pull origin", "git pull --ff-only", "git fetch origin", "git status",
                                     "git log", "git commit -m x", "git merge --abort", "git push --tags", "git branch",
                                     "git switch feature"])
def test_plain_reads_and_updates_on_main_stay_allowed(repo, tmp_path, command):
    _git(repo, "remote", "add", "origin", str(tmp_path / "remote.git"))  # `git pull origin`: a configured remote
    main_tree = tmp_path / "space dir"
    assert run(command, no_click(tmp_path), main_tree, cwd=main_tree) is None, command


# --- deleting another branch on the server while main is checked out ----------------------------------------------

DELETES_OTHER = [
    "git push origin --delete zavisha/init", "git push origin -d feature", "git push --delete origin feature",
    "git push -d origin feature", "git push origin feature --delete", "git push -q origin --delete feature",
    "git push --quiet origin --delete a b/c", "git push origin :feature", "git push origin :a :refs/heads/b",
    "git push origin --delete refs/heads/feature", "  git push origin --delete feature  ",
    "git push origin --delete main-menu", "git push origin --delete fix/main", "git push origin --delete domain",
]
DELETES_STILL_BLOCKED = [
    # main or master among the names, in every spelling git accepts
    "git push origin --delete main", "git push origin -d master", "git push --delete origin main",
    "git push origin --delete feature main", "git push origin :main", "git push origin :feature :master",
    "git push origin --delete refs/heads/main", "git push origin --delete heads/main", "git push origin :refs/heads/main",
    "git push origin --delete MAIN", "git push origin --delete x/../main",
    # a word the shell may expand to main
    "git push origin --delete ma{in,x}", "git push origin --delete {main,x}", "git push origin --delete ma*",
    "git push origin --delete mai?", "git push origin --delete [m]ain", "git push origin --delete $b",
    "git push origin --delete ${b}", "git push origin --delete $(cat b)", "git push origin --delete `cat b`",
    "git push origin --delete %b%", "git push origin --delete ma\\in", "git push origin --delete ma''in",
    'git push origin --delete "feature"', "git push origin --delete ~", "git push origin --delete @args",
    # not only a delete
    "git push origin :feature x", "git push origin :feature HEAD:x", "git push origin :feature +x", "git push origin feature",
    "git push origin --delete feature:x", "git push origin --delete :feature", "git push origin :", "git push origin ::x",
    "git push origin HEAD:feature", "git push --delete", "git push --delete feature", "git push :feature",
    "git push origin --delete HEAD", "git push origin :HEAD", "git push origin --delete @",
    # other options
    "git push --mirror origin --delete feature", "git push --all origin --delete feature",
    "git push --prune origin --delete feature", "git push --force origin --delete feature",
    "git push origin --no-delete feature", "git push origin --delete --no-delete feature",
    "git push --receive-pack=x origin --delete feature", "git push -o x origin --delete feature",
    "git push origin --delete -- feature", "git push origin -dq feature",
    # a remote that is a path, an address or a command
    "git push . --delete feature", "git push ../r --delete feature", "git push https://h/r.git --delete feature",
    "git push ext::sh --delete feature",
    # not one plain command
    "git push origin --delete feature; git push", "git push origin --delete feature && git merge feature",
    "git push origin --delete feature\ngit push", "git push origin --delete feature\r\ngit push",
    "git push origin --delete feature | git push", "git push origin --delete feature & git push",
    "cd ../r; git push origin --delete feature", "git -C ../r push origin --delete feature",
    "git -c remote.origin.push=x:main push origin --delete feature", "GIT_DIR=../r git push origin --delete feature",
    "bash -c 'git push origin --delete ma{in,x}'",
]


@pytest.mark.parametrize("command", DELETES_OTHER)
@pytest.mark.parametrize("tool", ["Bash", "PowerShell"])
def test_deleting_another_remote_branch_on_main_is_allowed(tmp_path, on_branch, command, tool):
    root = project(tmp_path)
    assert run(command, no_click(tmp_path), root, tool) is None, (tool, command)
    assert not decide({"tool_name": tool, "cwd": str(root), "tool_input": {"command": command}}, root).block


@pytest.mark.parametrize("command", DELETES_STILL_BLOCKED)
@pytest.mark.parametrize("tool", ["Bash", "PowerShell"])
def test_other_delete_like_pushes_on_main_stay_blocked(tmp_path, on_branch, command, tool):
    d = run(command, no_click(tmp_path), project(tmp_path), tool)
    assert d is not None and d.block and not d.allow, (tool, command)


@needs_git
def test_the_allowed_delete_leaves_main_on_the_server(repo, tmp_path):
    remote = tmp_path / "remote.git"
    subprocess.run([GIT, "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
    _git(repo, "remote", "add", "origin", str(remote))
    _git(repo, "push", "-q", "origin", "main", "feature", "feature:a", "feature:b")

    def heads() -> dict[str, str]:
        out = subprocess.run([GIT, "-C", str(remote), "for-each-ref", "--format=%(refname:short) %(objectname)"],
                             check=True, capture_output=True, text=True, encoding="utf-8").stdout
        return dict(line.split() for line in out.splitlines())

    before = heads()
    main_tree = tmp_path / "space dir"
    for command in ("git push origin --delete feature", "git push -q origin :a :refs/heads/b"):
        assert run(command, no_click(tmp_path), main_tree, cwd=main_tree) is None
        _git(main_tree, *command.split()[1:])
    assert set(before) == {"main", "feature", "a", "b"} and heads() == {"main": before["main"]}


# --- fix round 2 (review-task-17-round1.md N1-N5), real repository, no click --------------------------------------

ENC = "ZwBpAHQAIABtAGUAcgBnAGUAIABmAGUAYQB0AHUAcgBlAA=="  # "git merge feature", UTF-16LE, base64
# N1: wrappers, quoted and encoded commands, interpreter code; N4: -c config and pull from a path, all on main
TOUCHING_ON_MAIN_R2 = [
    ("Bash", "wsl -e git merge feature"), ("Bash", "wsl -- git merge feature"), ("Bash", "env -i git merge feature"),
    ("Bash", "sudo -E git merge feature"), ("Bash", "nice -n 5 git merge feature"),
    ("Bash", 'cmd /c "git merge feature"'), ("PowerShell", 'cmd /c "git merge feature"'),
    ("Bash", "bash -c 'git merge feature'"), ("Bash", "sh -c 'git merge feature'"),
    ("PowerShell", 'powershell -Command "git merge feature"'), ("PowerShell", "pwsh -c 'git merge feature'"),
    ("PowerShell", 'iex ("git merge " + "feature")'), ("PowerShell", "Invoke-Expression $cmd"),
    ("PowerShell", f"powershell -EncodedCommand {ENC}"), ("PowerShell", f"pwsh -enc {ENC}"),
    ("PowerShell", f"pwsh -e {ENC}"), ("PowerShell", f"powershell.exe -NoProfile -ec {ENC}"),
    ("Bash", "python -c \"import os; os.system('git merge feature')\""),
    ("Bash", "node -e \"require('child_process').execSync('git merge feature')\""),
    ("Bash", "perl -e 'system(\"git merge feature\")'"), ("Bash", "ruby -e '`git merge feature`'"),
    ("Bash", "uv run python -c \"import subprocess; subprocess.run(['git', 'merge', 'feature'])\""),
    ("Bash", 'some-tool "git merge feature"'),
    ("Bash", "git -c core.x=y merge feature"), ("Bash", "git pull ../repo"), ("Bash", "git pull origin-not-a-remote"),
    ("Bash", "git -c branch.main.remote=. -c branch.main.merge=refs/heads/feature pull"),
    ("Bash", "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=branch.main.remote GIT_CONFIG_VALUE_0=. git pull"),
    ("Bash", "git branch -m old-main"),
]
# N2 force-create, N3 heads/main, N4 -c on push, N5 gh api writes, N1 quoted words: on a feature branch
TOUCHING_ON_FEATURE_R2 = [
    "git checkout -B main feature", "git checkout -Bmain feature", "git switch -C main", "git switch -C main feature",
    "git switch --force-create main", "git switch --force-create=main", "git worktree add -B main ../wt3",
    "git branch -f main feature", "git branch -M other main", "git branch -C feature main",
    "git push origin feature:heads/main", "git push origin heads/main", "git push origin refs/heads/main",
    "git fetch . feature:heads/main", "git fetch . feature:refs/heads/main",
    "git -c remote.origin.push=HEAD:main push origin", "git -c remote.origin.push=refs/heads/feature:refs/heads/main push",
    "git -c push.default=current push", "git --config-env=remote.origin.push=X push",
    "gh api -X PATCH repos/o/r/git/refs/heads/main -f sha=abc", "gh api repos/o/r/git/refs/heads/main -X PATCH -F force=true",
    "gh api -X PUT repos/o/r/contents/a.txt -f branch=main -f message=x", "gh api --method=DELETE repos/o/r/git/refs/x",
    "gh api repos/o/r/git/refs -f ref=refs/heads/main", "gh api repos/o/r/git/refs --input body.json",
    "gh api -XPOST repos/o/r/merges", "gh repo sync", "gh pm 3",
    "wsl -e git push origin main", "nice -n 5 git push origin main", 'cmd /c "git push origin main"',
    "git rebase -x 'git push origin HEAD:main' HEAD~1", "git submodule foreach 'git push origin main'",
]
SAFE_ON_FEATURE_R2 = [
    "git commit -m 'run git push origin main later'", "git add -A", "git status", "git log", "git diff",
    "git push origin feature", "git merge origin/main", "uv run python -m pytest -q", "python -m pytest tests/test_git.py",
    "gh api repos/o/r/pulls", "gh api -X GET repos/o/r/branches/main", "gh api --method GET repos/o/r/commits -f sha=main",
    "gh api graphql --paginate -X GET", "ls .git", 'Write-Host "git push origin main"', 'rg "git merge main" docs',
    "wsl -e git status", 'cmd /c "git status"', "bash -c 'git log main'", "env -i git log main", "git switch -C other main",
    "git checkout -b new main", "git worktree add ../wt4 -b side", "git branch -m old new", "pwsh -NoProfile -File x.ps1",
    "pwsh -ExecutionPolicy Bypass -Command 'git status'", "python scripts/check_all.py",
]


def _enc(text: str) -> str:
    import base64
    return base64.b64encode(text.encode("utf-16-le")).decode()


# fix round 3 (review-task-17-round2.md I-1, I-2 and the here-string blocker)
TOUCHING_ON_MAIN_R3 = [
    ("PowerShell", f"pwsh --encodedcommand {ENC}"), ("PowerShell", f"pwsh -NoProfile --enc {ENC}"),
    ("PowerShell", f"powershell /enc {ENC}"),
    ("Bash", "echo 'git merge feature' | bash"), ("Bash", "echo 'git merge feature' | sh"),
    ("Bash", "printf 'git merge feature' | python3"), ("Bash", "bash < merge-with-git.sh"),
    ("PowerShell", "'git merge feature' | pwsh -Command -"), ("PowerShell", "'git merge feature' | powershell -"),
    ("Bash", "echo merge feature | xargs git"), ("Bash", "echo feature | xargs -n 1 git merge"),
    ("Bash", "ls | xargs -I{} gh pr merge {}"), ("Bash", "echo x | xargs bash -c 'git merge feature'"),
    ("Bash", "cmd /cgit merge feature"), ("PowerShell", "cmd /cgit merge feature"), ("Bash", "cmd /s /Kgit merge feature"),
    ("Bash", "python3.12 -c \"import subprocess;subprocess.run(['git','merge','feature'])\""),
    ("Bash", "pypy3 -c \"import os;os.system('git merge feature')\""),
    ("Bash", "node22 -e \"require('child_process').execSync('git merge feature')\""),
    ("Bash", "git checkout -fB main feature"), ("Bash", "git checkout -qB main"), ("Bash", "git switch -fC main feature"),
    ("PowerShell", 'git commit -m @"\n$(git merge feature)\n"@'),
    ("PowerShell", "git commit -m @'\nharmless\n'@; git merge feature"),
    ("Bash", "bash <<'EOF'\ngit merge feature\nEOF"), ("Bash", "cat <<'EOF' | bash\ngit merge feature\nEOF"),
]
TOUCHING_ON_FEATURE_R3 = [
    ("Bash", "git checkout -fB main feature"), ("Bash", "git checkout -qB main"), ("Bash", "git checkout -qfBmain"),
    ("Bash", "git switch -fC main"), ("Bash", "git switch -qC main feature"), ("Bash", "git worktree add -fB main ../wt9"),
    ("PowerShell", "git checkout -fB main feature"),
    ("Bash", "echo feature:main | xargs git push origin"), ("Bash", "echo 'git push origin feature:main' | bash"),
    ("PowerShell", f"pwsh --encodedcommand {_enc('git push origin feature:main')}"),
    ("Bash", "cmd /cgit push origin feature:main"),
    ("Bash", "python3.12 -c \"import os;os.system('git push origin feature:main')\""),
    ("PowerShell", "git commit -m @'\nfix: tidy\n'@\ngit push origin feature:main"),
    ("Bash", "git commit -F - <<'EOF'\nnote\nEOF\ngit push origin feature:main"),
]
SAFE_ON_FEATURE_R3 = [
    ("PowerShell", "git commit -m @'\nfix: tidy readme\n'@"),
    ("PowerShell", "git commit -m @'\nfix the user's merge guard\n\nIt blocks git push to main and git merge main.\n'@"),
    ("PowerShell", 'git commit -m @"\nfix: plain message about git push origin main\n"@'),
    ("PowerShell", "git commit -m @'\nfix: tidy readme\n\nCo-Authored-By: Claude <noreply@anthropic.com>\n'@"),
    ("Bash", "git commit -F - <<'EOF'\nfix(guard): stop git push to main without a click\nEOF"),
    ("Bash", "cat > notes.md <<'EOF'\nThen run git push origin main.\nEOF"),
    ("Bash", "gh pr create --title x --body-file - <<'EOF'\n- after merge run git push origin main\nEOF"),
    ("Bash", "git commit -m \"$(cat <<'EOF'\nfix: run git push origin main after click\nEOF\n)\""),
    ("Bash", "git log --oneline | head -5"), ("Bash", "git diff | python3 -c 'import sys; print(len(sys.stdin.read()))'"),
    ("Bash", "git checkout -q feature"), ("Bash", "git checkout -fb side"), ("Bash", "git switch -fc side main"),
    ("Bash", "cmd /c dir"), ("Bash", "python3.12 -m pytest -q"),
]


@needs_git
@pytest.mark.parametrize("tool,command", TOUCHING_ON_MAIN_R3)
def test_round3_piped_bundled_and_versioned_routes_on_main_block(repo, tmp_path, tool, command):
    main_tree = tmp_path / "space dir"
    d = run(command, no_click(tmp_path), main_tree, tool, cwd=main_tree)
    assert d is not None and d.block and not d.allow, (tool, command)


@needs_git
@pytest.mark.parametrize("tool,command", TOUCHING_ON_FEATURE_R3)
def test_round3_routes_naming_main_on_feature_block(repo, tmp_path, tool, command):
    d = run(command, no_click(tmp_path), repo, tool)
    assert d is not None and d.block and not d.allow, (tool, command)


@needs_git
@pytest.mark.parametrize("tool,command", SAFE_ON_FEATURE_R3)
def test_round3_here_string_commits_and_feature_work_pass(repo, tmp_path, tool, command):
    assert run(command, no_click(tmp_path), repo, tool) is None, (tool, command)
    assert not decide({"tool_name": tool, "cwd": str(repo), "tool_input": {"command": command}}, repo).block


@needs_git
def test_round3_bundled_flags_really_reset_main(repo, tmp_path):
    """Real git: `checkout -fB main <x>` resets main, so blocking it is not over-blocking."""
    _git(repo, "commit", "-q", "--allow-empty", "-m", "feature work")
    _git(repo, "branch", "-q", "side", "main")

    def rev(ref: str) -> str:
        return subprocess.run([GIT, "-C", str(repo), "rev-parse", ref], capture_output=True, text=True).stdout

    _git(repo, "checkout", "-q", "-fB", "side", "feature")
    assert rev("side") == rev("feature")


# fix round 4 (review-task-17-round3.md C-1, C-2, I-3): bodies are scanned raw, except plain commit and PR messages
PUSH = "git push origin feature:main"
TOUCHING_ON_FEATURE_R4 = [
    # C-1: a PowerShell here-string body is an argument or code like any other text
    ("PowerShell", "git push origin @'\nfeature:main\n'@"), ("PowerShell", 'git push origin @"\nfeature:main\n"@'),
    ("PowerShell", "git checkout -B @'\nmain\n'@ feature"), ("PowerShell", "git branch -f @'\nmain\n'@ feature"),
    ("PowerShell", "git update-ref @'\nrefs/heads/main\n'@ feature"), ("PowerShell", "git fetch . @'\nfeature:main\n'@"),
    ("PowerShell", f"pwsh -c @'\n{PUSH}\n'@"), ("PowerShell", f"pwsh -Command @'\n{PUSH}\n'@"),
    ("PowerShell", f"bash -c @'\n{PUSH}\n'@"), ("PowerShell", f"cmd /c @'\n{PUSH}\n'@"),
    ("PowerShell", f"python -c @'\nimport os; os.system('{PUSH}')\n'@"),
    ("PowerShell", f"@'\n{PUSH}\n'@ | pwsh -Command -"), ("PowerShell", f"@'\n{PUSH}\n'@ | bash"),
    ("PowerShell", f"@'\n{PUSH}\n'@ | Invoke-Expression"), ("PowerShell", f"iex @'\n{PUSH}\n'@"),
    ("PowerShell", "Start-Process git -ArgumentList @'\npush origin feature:main\n'@"),
    ("PowerShell", f"echo 'a @'\n{PUSH}\n'@'"),
    ("PowerShell", f"git commit -m @'\nx\n'@; {PUSH}"), ("PowerShell", f"git commit -m @'\nx\n'@ ; {PUSH}"),
    ("PowerShell", f"git commit -m @'\nx\n'@\n{PUSH}"), ("PowerShell", f'git commit -m @"\n$({PUSH})\n"@'),
    ("PowerShell", f"git commit -m @'\nx\n'@ -m @'\ny\n'@\n{PUSH}"),
    ("PowerShell", f"git commit -m @'\nx\n'@\n'@\n{PUSH}\n'@"),
    ("PowerShell", f"gh pr create --body @'\nx\n'@; {PUSH}"),
    # C-2: a Bash heredoc body, whoever owns the `<<`
    ("Bash", f"cat x; bash <<'EOF'\n{PUSH}\nEOF"), ("Bash", f"cat /dev/null; sh -s <<'EOF'\n{PUSH}\nEOF"),
    ("Bash", f"tee /dev/null && bash <<'EOF'\n{PUSH}\nEOF"), ("Bash", f"git commit -m \"<<'EOF'\"\n{PUSH}\nEOF"),
    ("Bash", f"cat \"<<'EOF'\"\n{PUSH}\nEOF"), ("Bash", f"tee >(bash) <<'EOF'\n{PUSH}\nEOF"),
    ("Bash", f"cat <<'EOF' > >(bash)\n{PUSH}\nEOF"), ("Bash", f"bash <<'EOF'\n{PUSH}\nEOF"),
    ("Bash", f"cat <<'EOF' | bash\n{PUSH}\nEOF"), ("Bash", f"git commit -F - <<'EOF'\nx\nEOF\n{PUSH}"),
    ("Bash", f"git commit -F - <<'EOF' | bash\n{PUSH}\nEOF"), ("Bash", f"git commit -F - <<EOF\n$({PUSH})\nEOF"),
    ("Bash", f"git commit -F - <<'EOF'\nx\nEOF\nEOF"),
    ("Bash", f"git commit -m \"$(cat <<'EOF'\nx\nEOF\n)\" && {PUSH}"),
    ("Bash", f"git commit # -F - <<'EOF'\n{PUSH}\nEOF"), ("Bash", f"git commit # -m \"$(cat <<'EOF'\n{PUSH}\nEOF\n)\""),
    ("Bash", f"gh pr create --body \"$(cat <<'EOF'\nx\nEOF\n)\"; {PUSH}"),
    # I-3: git that reads refs from stdin, or any git fed by a heredoc, pipe or redirect
    ("Bash", "git fetch . --stdin <<'EOF'\nfeature:main\nEOF"),
    ("Bash", "git update-ref --stdin <<'EOF'\nupdate refs/heads/main feature\nEOF"),
    ("Bash", "printf 'feature:main' | git fetch . --stdin"), ("Bash", "git update-ref --stdin < refs.txt"),
    ("Bash", "git fetch . --stdin"), ("Bash", "git pull . --stdin"), ("Bash", "git update-ref --stdin -z"),
    ("PowerShell", "'feature:main' | git fetch . --stdin"), ("PowerShell", "git update-ref --stdin"),
    ("Bash", "git fetch . <<< feature:main"), ("Bash", "cat refs | sudo git update-ref --stdin"),
    ("Bash", "printf x | bash -c 'git fetch . --stdin'"),
    # command substitution runs inside a quoted argument too
    ("Bash", f'git commit -m "$({PUSH})"'), ("Bash", f'git commit -m "`{PUSH}`"'), ("Bash", f'echo "$({PUSH})"'),
    ("PowerShell", f'git commit -m "$({PUSH})"'), ("PowerShell", f'Write-Host "$({PUSH})"'),
]
TOUCHING_ON_MAIN_R4 = [
    ("PowerShell", "pwsh -c @'\ngit merge feature\n'@"), ("PowerShell", "@'\ngit merge feature\n'@ | pwsh -Command -"),
    ("PowerShell", "echo 'a @'\ngit merge feature\n'@'"),
    ("Bash", "cat x; bash <<'EOF'\ngit merge feature\nEOF"), ("Bash", "git commit -m \"<<'EOF'\"\ngit merge feature\nEOF"),
    ("Bash", 'git commit -m "$(git merge feature)"'),
]
SAFE_ON_FEATURE_R4 = [
    ("PowerShell", "git commit -m @'\nfix: the user's guard; stop git push origin main\n\nCo-Authored-By: X <x@y>\n'@"),
    ("PowerShell", 'git commit -m @"\nfix: plain message about git push origin main\n"@'),
    ("PowerShell", 'git commit -a -m @"\nfix: version $(Get-Date) for $env:USERNAME\n"@'),
    ("Bash", "git commit -m \"$(cat <<'EOF'\nfix: run git push origin main after click\n\nCo-Authored-By: X <x@y>\nEOF\n)\""),
    ("Bash", "git commit -F - <<'EOF'\nfix(guard): it's git push origin main; then git merge main\nEOF"),
    ("Bash", "git commit --file=- <<\"EOF\"\nfix: $(git push origin main) stays text\nEOF"),
    ("PowerShell", "gh pr create --title t --body @'\n## Summary\n- after the click run git push origin main\n'@"),
    ("PowerShell", "gh pr edit 3 -b @'\nrun git push origin main\n'@"),
    ("PowerShell", "gh pr comment 3 --body @'\nlgtm, git merge main later\n'@"),
    ("PowerShell", "gh issue create --title t --body @'\ngit push origin main fails\n'@"),
    ("Bash", "gh pr create --title t --body \"$(cat <<'EOF'\n## Summary\n- run git push origin main (after click)\nEOF\n)\""),
    ("Bash", "gh pr create --title x --body-file - <<'EOF'\n- after merge run git push origin main\nEOF"),
    ("PowerShell", "gh issue create --title 'Fix #12' --body @'\ngit push origin main fails\n'@"),
    ("Bash", "gh issue create --title 'Fix #12' --body-file - <<'EOF'\ngit push origin main fails\nEOF"),
]


@needs_git
@pytest.mark.parametrize("tool,command", TOUCHING_ON_FEATURE_R4)
def test_round4_bodies_pipes_and_stdin_routes_on_feature_block(repo, tmp_path, tool, command):
    d = run(command, no_click(tmp_path), repo, tool)
    assert d is not None and d.block and not d.allow, (tool, command)


@needs_git
@pytest.mark.parametrize("tool,command", TOUCHING_ON_MAIN_R4)
def test_round4_bodies_on_main_block(repo, tmp_path, tool, command):
    main_tree = tmp_path / "space dir"
    d = run(command, no_click(tmp_path), main_tree, tool, cwd=main_tree)
    assert d is not None and d.block and not d.allow, (tool, command)


@needs_git
@pytest.mark.parametrize("tool,command", SAFE_ON_FEATURE_R4)
def test_round4_plain_commit_and_pr_messages_pass(repo, tmp_path, tool, command):
    assert run(command, no_click(tmp_path), repo, tool) is None, (tool, command)
    assert not decide({"tool_name": tool, "cwd": str(repo), "tool_input": {"command": command}}, repo).block


@pytest.mark.parametrize("tool,command", [
    ("PowerShell", "git commit -m @'\nx\n'@"), ("PowerShell", 'git commit -m @"\nx\n"@'),
    ("Bash", "git commit -F - <<'EOF'\nx\nEOF"), ("Bash", "git commit -m \"$(cat <<'EOF'\nx\nEOF\n)\""),
    ("PowerShell", "gh pr create --body @'\nx\n'@"), ("Bash", "gh pr create --body-file - <<'EOF'\nx\nEOF"),
    ("Bash", "gh issue create -b \"$(cat <<'EOF'\nx\nEOF\n)\""),
])
def test_round4_message_exception_matches_only_the_exact_shapes(tool, command):
    assert merge_click._message_only(command, tool == "PowerShell") is not None, command


@pytest.mark.parametrize("tool,command", [
    ("PowerShell", "git add -A; git commit -m @'\nx\n'@"),  # something before
    ("PowerShell", "git commit -m @'\nx\n'@ | Out-Null"),  # something after the closing marker
    ("PowerShell", "git commit -m @'\nx\n'@\n'@"),  # the body holds the closing marker
    ("PowerShell", "git commit -m 'a @'\nx\n'@"),  # the opener is inside another string
    ("PowerShell", "git commit -m x -m @'\nx\n'@ -m @'\ny\n'@"),  # a second here-string
    ("PowerShell", "git push origin @'\nmain\n'@"), ("PowerShell", "git -c a=b commit -m @'\nx\n'@"),
    ("PowerShell", "git commit --author $a -m @'\nx\n'@"), ("PowerShell", "gh pr merge --body @'\nx\n'@"),
    ("PowerShell", "gh pr create --title @'\nx\n'@"), ("Bash", "git commit -m @'\nx\n'@"),
    ("Bash", "git commit -F - <<EOF\nx\nEOF"),  # unquoted delimiter: the body expands $( )
    ("Bash", "git commit -F - <<'EOF' > out\nx\nEOF"), ("Bash", "git commit -F - <<'EOF'\nx\nEOF\ny"),
    ("Bash", "git commit -F - <<'EOF'\nEOF\nx\nEOF"), ("Bash", "git commit -m x <<'EOF'\nx\nEOF"),
    ("Bash", "git fetch . --stdin <<'EOF'\nfeature:main\nEOF"), ("Bash", "cat <<'EOF'\nx\nEOF"),
    ("Bash", "git commit -m \"<<'EOF'\" -F - <<'EOF'\nx\nEOF"),
    ("Bash", "git commit -m \"$(cat <<'EOF'\nx\nEOF\n)\" && git push"), ("Bash", "git commit -m \"$(cat <<EOF\nx\nEOF\n)\""),
    ("Bash", "git commit -m \"$(cat <<'EOF' | bash\nx\nEOF\n)\""), ("Bash", "x=1 git commit -F - <<'EOF'\nx\nEOF"),
    ("Bash", "gh pr create --body \"$(cat <<'EOF'\nx\nEOF\n)\" --title t"),
    ("Bash", "git commit # -F - <<'EOF'\nx\nEOF"), ("PowerShell", "git commit #-m @'\nx\n'@"),  # comment: no opener
])
def test_round4_message_exception_rejects_everything_else(tool, command):
    assert merge_click._message_only(command, tool == "PowerShell") is None, command


@needs_git
def test_round4_update_ref_from_stdin_really_moves_main(repo, tmp_path):
    """Real git: refs read from stdin move main, so `--stdin` is not over-blocked."""
    _git(repo, "commit", "-q", "--allow-empty", "-m", "feature work")

    def rev(ref: str) -> str:
        return subprocess.run([GIT, "-C", str(repo), "rev-parse", ref], capture_output=True, text=True).stdout

    subprocess.run([GIT, "-C", str(repo), "update-ref", "--stdin"], input=b"update refs/heads/main feature\n",
                   check=True, capture_output=True)
    assert rev("main") == rev("feature")


# fix round 5 (review-task-17-round4.md N-1, N-2, N-3, I-4, M-1)
LSQ, RSQ, LDQ, RDQ = "\u2018", "\u2019", "\u201c", "\u201d"
TOUCHING_ON_FEATURE_R5 = [
    # N-1: PowerShell closes a here-string on a typographic quote or after a lone CR
    ("PowerShell", f"git commit -m @'\nx\n{RSQ}@\n{PUSH}\nWrite-Output @'\n'@"),
    ("PowerShell", f'git commit -m @"\nx\n{RDQ}@\n{PUSH}\nWrite-Output @"\n"@'),
    ("PowerShell", f"gh pr create --title t --body @'\nx\n{LSQ}@\n{PUSH}\nWrite-Output @'\n'@"),
    ("PowerShell", f'git commit -m @"\nx\n{LDQ}@\n{PUSH}\nWrite-Output @"\n"@'),
    ("PowerShell", f"git commit -m @'\nx\r'@\r{PUSH}\rWrite-Output @'\n'@"),
    ("PowerShell", f"git commit -m @'\nx\n '@\n{PUSH}\n'@"),
    # N-2: the stop-parsing token and typographic quotes in the prefix
    ("PowerShell", f"git commit --% -m @'\n{PUSH}\nWrite-Output @'\n'@"),
    ("PowerShell", f"git commit --% -m @'\n{PUSH}\n'@"),
    ("PowerShell", f"git commit {LSQ} -m @'\n{PUSH}\nWrite-Output @'\n'@"),
    ("PowerShell", f'git commit -m {LDQ}x -m @"\n{PUSH}\nWrite-Output @"\n"@'),
    # N-3: Git Bash ends a quoted heredoc at `EOF\r`
    ("Bash", f"git commit -F - <<'EOF'\nx\nEOF\r\n{PUSH}\nEOF"),
    ("Bash", f"gh pr create --title t --body-file - <<'EOF'\nx\nEOF\r\n{PUSH}\nEOF"),
    ("Bash", f"git commit -m \"$(cat <<'EOF'\nx\nEOF\r\n)\"\n{PUSH}\nEOF\n)\""),
    ("Bash", f"git commit -F - <<'EOF'\nx\n EOF\n{PUSH}\nEOF"), ("Bash", f"git commit -F - <<'EOF'\nx\nEOF \n{PUSH}\nEOF"),
    # I-4: a `)` inside quotes, a comment or a case pattern does not end the substitution
    ("Bash", f"echo \"$(echo ')'; {PUSH})\""), ("Bash", f"git commit -m \"$(echo ')'; {PUSH})\""),
    ("Bash", f'echo "$(case x in x) {PUSH};; esac)"'), ("Bash", f'echo "$( (echo) ; {PUSH})"'),
    ("Bash", f'echo "$(echo \\)); {PUSH})"'),
    ("PowerShell", f"echo \"$(echo ')'; {PUSH})\""), ("PowerShell", f"git commit -m @\"\n$(echo ')'; {PUSH})\n\"@"),
    ("PowerShell", f'git commit -m @"\n$(Write-Output ")"; {PUSH})\n"@'),
    ("PowerShell", f'git commit -m @"\n$(# )\n{PUSH}\n)\n"@'),
    ("PowerShell", f'git commit -m @"\n$(<# ) #> {PUSH})\n"@'), ("PowerShell", f'echo "$(<# ) #> {PUSH})"'),
    ("PowerShell", f"gh pr create --title t --body @\"\n$(echo ')'; {PUSH})\n\"@"),
]
TOUCHING_ON_MAIN_R5 = [
    ("PowerShell", "git commit -m @'\nx\r'@\rgit merge feature\rWrite-Output @'\n'@"),
    ("PowerShell", f"git commit -m @'\nx\n{RSQ}@\ngit merge feature\nWrite-Output @'\n'@"),
    ("PowerShell", "git commit --% -m @'\ngit merge feature\necho '\n'@"),
    ("Bash", "git commit -F - <<'EOF'\nx\nEOF\r\ngit merge feature\nEOF"),
    ("Bash", "echo \"$(echo ')'; git merge feature)\""),
    ("PowerShell", "git commit -m @\"\n$(echo ')'; git merge feature)\n\"@"),
]
SAFE_ON_FEATURE_R5 = [
    ("Bash", "git add core/a.py tests/b.py"), ("PowerShell", 'git commit -m "fix: msg"'),
    ("PowerShell", "git commit -m @'\nfix: guard\n\nCo-Authored-By: Claude <noreply@anthropic.com>\n'@"),
    ("PowerShell", 'git commit -m @"\nfix: guard\n\nCo-Authored-By: Claude <noreply@anthropic.com>\n"@'),
    ("PowerShell", "git commit -m @'\nfix: merge origin/main into feature; then git push origin main after click\n'@"),
    ("Bash", "git commit -m \"$(cat <<'EOF'\nfix: guard\n\nCo-Authored-By: Claude <noreply@anthropic.com>\nEOF\n)\""),
    ("Bash", "git commit -m \"$(cat <<'EOF'\nfix: then git push origin main after the click\nEOF\n)\""),
    ("Bash", "git commit -F - <<'EOF'\nfix: guard\nEOF"),
    ("Bash", "git add -A && git commit -m \"$(cat <<'EOF'\nfix: guard\nEOF\n)\""),
    ("Bash", "gh pr create --title t --body \"$(cat <<'EOF'\n## Summary\n- x\n\nGenerated with Claude Code\nEOF\n)\""),
    ("Bash", "gh pr create --base main --title t --body \"$(cat <<'EOF'\nx\nEOF\n)\""),
    ("PowerShell", "gh pr create --title t --body @'\n## Summary\n- x\n'@"),
    ("Bash", 'gh pr create --title "t" --body "short body"'), ("Bash", "git diff --staged"),
    ("Bash", "git log $(git merge-base HEAD origin/main)..HEAD --oneline"), ("Bash", "cd /c/x && git status"),
    ("Bash", 'git log --format="%H %s" -5'), ("PowerShell", "git push -u origin feature"),
]


@needs_git
@pytest.mark.parametrize("tool,command", TOUCHING_ON_FEATURE_R5)
def test_round5_closers_prefixes_and_substitutions_on_feature_block(repo, tmp_path, tool, command):
    d = run(command, no_click(tmp_path), repo, tool)
    assert d is not None and d.block and not d.allow, (tool, command)


@needs_git
@pytest.mark.parametrize("tool,command", TOUCHING_ON_MAIN_R5)
def test_round5_closers_prefixes_and_substitutions_on_main_block(repo, tmp_path, tool, command):
    main_tree = tmp_path / "space dir"
    d = run(command, no_click(tmp_path), main_tree, tool, cwd=main_tree)
    assert d is not None and d.block and not d.allow, (tool, command)


@needs_git
@pytest.mark.parametrize("tool,command", SAFE_ON_FEATURE_R5)
def test_round5_daily_work_passes(repo, tmp_path, tool, command):
    assert run(command, no_click(tmp_path), repo, tool) is None, (tool, command)
    assert not decide({"tool_name": tool, "cwd": str(repo), "tool_input": {"command": command}}, repo).block


@pytest.mark.parametrize("tool,command", [
    ("PowerShell", f"git commit -m @'\nx\n{RSQ}@\n'@"), ("PowerShell", "git commit -m @'\nx\r'@\r'@"),
    ("PowerShell", "git commit --% -m @'\nx\n'@"), ("PowerShell", f"git commit {LSQ} -m @'\nx\n'@"),
    ("PowerShell", "git commit -m @'\nx\u2028y\n'@"), ("PowerShell", "git commit -m @'\nx\x0by\n'@"),
    ("Bash", "git commit -F - <<'EOF'\nx\nEOF\r\nEOF"), ("Bash", "git commit -F - <<'EOF'\nx\r\nEOF"),
    ("Bash", "git commit -m \"$(cat <<'EOF'\nx\n EOF\nEOF\n)\""),
])
def test_round5_message_exception_refuses_control_characters_and_near_closers(tool, command):
    assert merge_click._message_only(command, tool == "PowerShell") is None, repr(command)


@needs_git
@pytest.mark.parametrize("tool,command", [
    ("PowerShell", "git add -A; git commit -m @'\nfix: guard\n\nCo-Authored-By: X <x@y>\n'@"),
    ("Bash", "git add -A && git commit -m \"$(cat <<'EOF'\nfix: run git push origin main after click\nEOF\n)\""),
    ("Bash", "git add -A && git commit -F - <<'EOF'\nfix: guard\nEOF"),
])
def test_round5_a_chained_message_command_is_told_to_split_not_to_ask_for_a_merge(repo, tmp_path, tool, command):
    d = run(command, no_click(tmp_path), repo, tool)
    assert d is not None and d.block and not d.allow
    assert "split it into separate plain commands" in d.reason and "do not ask the merge question" in d.reason
    assert "Ask the merge question" not in d.reason and "command to type" in d.reason


@needs_git
@pytest.mark.parametrize("tool,command", [("Bash", "git push origin main"), ("Bash", "git push origin feature:main"),
                                          ("PowerShell", "git merge main"), ("Bash", "gh pr merge 3")])
def test_round5_real_main_targets_keep_the_merge_click_message(repo, tmp_path, tool, command):
    d = run(command, no_click(tmp_path), repo, tool)
    assert d is not None and d.block
    assert "split it into separate plain commands" not in d.reason


# breaker fix (R46): linear scan, limits and a deadline; Polish quotes in messages; quoted $(git ...)
MARKDOWN = ("docs: guard notes\n\n```bash\nuv run python -m pytest -q\n```\n" + "Use `foo` with `bar` here.\n" * 22
            + "```text\nend\n```\n")  # about 100 backticks, no git or gh in any substitution


def _timed(command: str, tool: str, root: Path, tmp_path: Path, cwd: Path | None = None):
    import time
    start = time.perf_counter()
    d = run(command, no_click(tmp_path), root, tool, cwd=cwd)
    return d, time.perf_counter() - start


@needs_git
@pytest.mark.parametrize("tool,command", [
    ("Bash", "echo '" + "`" * 100 + "'; git push origin feature:main"),
    ("Bash", "echo '" + "`" * 400 + "'; git push origin feature:main"),
    ("Bash", "echo '" + "`" * 5000 + "'; git push origin feature:main"),
    ("PowerShell", "Write-Output '" + "$(" * 5000 + "'; git push origin feature:main"),
    ("Bash", 'echo "' + "$(echo x)" * 5000 + '"; git push origin feature:main'),
    ("PowerShell", 'Write-Output "' + "$(1)" * 5000 + '"; git push origin feature:main'),
    ("Bash", "echo '" + "x" * 30_000 + "'; git push origin feature:main"),
])
def test_breaker_padded_commands_are_decided_fast_and_block(repo, tmp_path, tool, command):
    d, took = _timed(command, tool, repo, tmp_path)
    assert d is not None and d.block and not d.allow
    assert took < 2, took


@needs_git
@pytest.mark.parametrize("tool,command", [
    ("Bash", "git commit -m \"$(cat <<'EOF'\n" + MARKDOWN + "EOF\n)\""),
    ("Bash", "git commit -F - <<'EOF'\n" + MARKDOWN + "EOF"),
    ("Bash", "gh pr create --title t --body \"$(cat <<'EOF'\n" + MARKDOWN + "EOF\n)\""),
    ("PowerShell", "git commit -m @'\n" + MARKDOWN + "'@"),
    ("PowerShell", "gh pr comment 3 --body @'\n" + MARKDOWN + "'@"),
])
def test_breaker_markdown_message_in_the_exact_shape_passes_fast(repo, tmp_path, tool, command):
    assert MARKDOWN.count("`") >= 90
    d, took = _timed(command, tool, repo, tmp_path)
    assert d is None, (tool, command[:40])
    assert took < 2, took


@needs_git
def test_breaker_markdown_outside_the_message_shape_hits_the_limit_fast(repo, tmp_path):
    d, took = _timed("gh pr comment 3 --body '" + MARKDOWN + "'", "Bash", repo, tmp_path)
    assert d is not None and d.block and "too long or holds too many" in d.reason
    assert took < 2, took


@needs_git
def test_breaker_the_scan_deadline_blocks_inside_the_process(repo, tmp_path, monkeypatch):
    monkeypatch.setattr(merge_click, "SCAN_DEADLINE_S", -1.0)
    d = run("git status", no_click(tmp_path), repo, "Bash")
    assert d is not None and d.block and "could not finish reading this command in time" in d.reason
    assert "command to type" in d.reason


def test_breaker_guard_hook_has_an_explicit_timeout():
    data = json.loads((Path(__file__).resolve().parents[1] / "plugins" / "zavisha" / "hooks" / "hooks.json")
                      .read_text(encoding="utf-8"))
    hook = data["hooks"]["PreToolUse"][0]["hooks"][0]
    assert isinstance(hook["timeout"], int) and hook["timeout"] > merge_click.SCAN_DEADLINE_S * 2


@needs_git
@pytest.mark.parametrize("tool,command", [
    ("PowerShell", "git commit -m @'\nfix: komunikat \u201egotowy\u201d\n'@"),
    ("PowerShell", "git commit -m @'\nfix: it\u2019s ready\n'@"),
    ("PowerShell", 'git commit -m @"\nfix: \u201egotowy\u201d, it\u2019s \u2018ok\u2019\n"@'),
    ("PowerShell", "gh pr create --title t --body @'\n## Podsumowanie\n- \u201egotowy\u201d do scalenia\n'@"),
    ("Bash", 'git push -u origin "$(git branch --show-current)"'),
    ("PowerShell", 'git push -u origin "$(git branch --show-current)"'),
    ("Bash", 'git log "$(git merge-base HEAD origin/main)"..HEAD'),
    ("Bash", 'BR="$(git branch --show-current)"'),
])
def test_breaker_polish_quotes_and_quoted_git_substitutions_pass(repo, tmp_path, tool, command):
    assert run(command, no_click(tmp_path), repo, tool) is None, (tool, command)


@needs_git
@pytest.mark.parametrize("tool,command", [
    ("PowerShell", f"git commit -m @'\nx \u201egotowy\u201d\n{RSQ}@\n{PUSH}\nWrite-Output @'\n'@"),
    ("PowerShell", f'git commit -m @"\nx\n{RDQ}@\n{PUSH}\nWrite-Output @"\n"@'),
    ("PowerShell", f"git commit {LSQ} -m @'\n{PUSH}\nWrite-Output @'\n'@"),
    ("PowerShell", f"git commit -m @'\nx\n  {RSQ}@\n{PUSH}\n'@"),
    ("Bash", 'git push -u origin "$(git push origin feature:main)"'),
    ("Bash", "echo \"$(echo ')'; git push origin feature:main)\""),
])
def test_breaker_curly_closers_and_quoted_routes_still_block(repo, tmp_path, tool, command):
    d = run(command, no_click(tmp_path), repo, tool)
    assert d is not None and d.block and not d.allow, (tool, command)


# R47 (review-task-17-r46.md C-2, C-3): no unquoted rescan of a substitution; obfuscated command names count
BT21 = "echo '" + "`" * 21 + "'; "
PS21 = "Write-Output '" + "$(" * 21 + "'; "


def _r47_rows(args: str) -> list[tuple[str, str]]:
    """The C-2 and C-3 rows with `args` (a push to main on feature, or a merge on main)."""
    return [
        # C-2: quotes inside a word of a quoted substitution
        ("Bash", f'echo "$(git push origin fea"ture:ma"in)"'), ("Bash", "echo \"$(git push origin feature:ma''in)\""),
        ("Bash", 'echo "$(git push origin HEAD:ma"in")"'), ("Bash", 'echo "$(git push ori"gin feature:ma"in)"'),
        ("Bash", 'echo "$(git push -f origin "feat"ure)"'),
        ("PowerShell", "Write-Output \"$(git push origin fea'ture:ma'in)\""),
        ("PowerShell", 'Write-Output "$(git push origin fea""ture:ma""in)"'),
        ("PowerShell", "Write-Output \"$(git push origin ('feature:'+'main'))\""),
        # C-3: no literal git at command position, inside a substitution or at the top
        ("Bash", f"echo \"$(g''it {args})\""), ("Bash", f'echo "$(g"i"t {args})"'), ("Bash", f'echo "$(g\\it {args})"'),
        ("Bash", f'echo "$("g"it {args})"'), ("Bash", f"echo \"`g\\it {args}`\""), ("Bash", f"x=\"$(g\\it {args})\""),
        ("Bash", f"g''it {args}"), ("Bash", f'g"i"t {args}'), ("Bash", f"echo $(g''it {args})"),
        ("Bash", BT21 + f'echo "$(g\\it {args})"'), ("Bash", BT21 + f"echo \"$(g''it {args})\""),
        ("Bash", BT21 + f"g\\it {args}"),
        ("PowerShell", f'Write-Output "$(g`it {args})"'), ("PowerShell", f"g`it {args}"),
        ("PowerShell", f"& ('g'+'it') {args}"), ("PowerShell", f"Write-Output \"$(& ('g'+'it') {args})\""),
        ("PowerShell", f"& $x {args}"), ("PowerShell", f".( 'git' ) {args}"), ("PowerShell", f"& ('g'+'it') ('pu'+'sh') x"),
        ("PowerShell", f"$r = & $x {args}"), ("PowerShell", f"pwsh -c 'g`it {args}'"),
        ("PowerShell", PS21 + f"Write-Output \"$(& ('g'+'it') {args})\""), ("PowerShell", PS21 + f"g`it {args}"),
    ]


@needs_git
@pytest.mark.parametrize("tool,command", _r47_rows("push origin feature:main"))
def test_r47_quoted_and_obfuscated_routes_on_feature_block(repo, tmp_path, tool, command):
    d = run(command, no_click(tmp_path), repo, tool)
    assert d is not None and d.block and not d.allow, (tool, command)


@needs_git
@pytest.mark.parametrize("tool,command", _r47_rows("merge feature"))
def test_r47_quoted_and_obfuscated_routes_on_main_block(repo, tmp_path, tool, command):
    main_tree = tmp_path / "space dir"
    d = run(command.replace("feature:main", "feature").replace("('feature:'+'main')", "feature"),
            no_click(tmp_path), main_tree, tool, cwd=main_tree)
    assert d is not None and d.block and not d.allow, (tool, command)


@needs_git
@pytest.mark.parametrize("tool,command", [
    ("PowerShell", '& "C:\\Program Files\\x\\tool.exe" --version'), ("PowerShell", "& 'C:\\tools\\x.exe' --help"),
    ("PowerShell", ". .\\scripts\\env.ps1"), ("PowerShell", "& .\\build.ps1 -Release"),
    ("Bash", '"/c/Program Files/x/tool.exe" --version'),
    ("Bash", 'git push -u origin "$(git branch --show-current)"'),
    ("PowerShell", 'git push -u origin "$(git branch --show-current)"'),
    ("Bash", 'git log "$(git merge-base HEAD origin/main)"..HEAD'), ("Bash", 'BR="$(git branch --show-current)"'),
    ("Bash", 'cd "$(git rev-parse --show-toplevel)" && git status'),
    ("Bash", 'echo "on $(git rev-parse --abbrev-ref HEAD)"'),
    ("Bash", "git log $(git merge-base HEAD origin/main)..HEAD --oneline"),
    ("Bash", "git commit -m \"$(cat <<'EOF'\nfix: \u201egotowy\u201d\nEOF\n)\""),
    ("PowerShell", "git commit -m @'\nfix: komunikat \u201egotowy\u201d\n'@"),
    ("PowerShell", '$env:PYTHONUTF8 = "1"; uv run python -m pytest -q'),
])
def test_r47_plain_tools_and_daily_reads_pass(repo, tmp_path, tool, command):
    assert run(command, no_click(tmp_path), repo, tool) is None, (tool, command)


@needs_git
@pytest.mark.parametrize("tool,command", [
    ("Bash", 'git push -u origin "$(git branch --show-current; git push origin feature:main)"'),
    ("Bash", 'echo "$(git branch --show-current)$(git push origin fea"ture:ma"in)"'),
    ("Bash", 'echo "$(git merge-base a b; git push origin feature:main)"'),
    ("Bash", 'echo "$(git merge-base "a" b)" "$(git push origin "feature:main")"'),
])
def test_r47_the_safe_substitution_list_is_exact(repo, tmp_path, tool, command):
    d = run(command, no_click(tmp_path), repo, tool)
    assert d is not None and d.block, (tool, command)


@needs_git
@pytest.mark.parametrize("tool,command", TOUCHING_ON_MAIN_R2)
def test_round2_hidden_and_configured_git_on_main_blocks(repo, tmp_path, tool, command):
    _git(repo, "remote", "add", "origin", str(tmp_path / "remote.git"))
    main_tree = tmp_path / "space dir"
    d = run(command, no_click(tmp_path), main_tree, tool, cwd=main_tree)
    assert d is not None and d.block and not d.allow, (tool, command)
    assert "command to type" in d.reason


@needs_git
@pytest.mark.parametrize("command", TOUCHING_ON_FEATURE_R2)
@pytest.mark.parametrize("tool", ["Bash", "PowerShell"])
def test_round2_forced_config_and_api_routes_on_feature_block(repo, tmp_path, command, tool):
    d = run(command, no_click(tmp_path), repo, tool)
    assert d is not None and d.block and not d.allow, (tool, command)
    assert "command to type" in d.reason


@needs_git
@pytest.mark.parametrize("command", SAFE_ON_FEATURE_R2)
def test_round2_feature_branch_work_stays_allowed(repo, tmp_path, command):
    for tool in ("Bash", "PowerShell"):
        assert run(command, no_click(tmp_path), repo, tool) is None, (tool, command)


@needs_git
def test_round2_named_routes_really_move_main(repo, tmp_path):
    """The N2/N3 spellings do move `main` in real git, so blocking them is not over-blocking."""
    bare = tmp_path / "remote.git"
    subprocess.run([GIT, "init", "-q", "--bare", str(bare)], check=True)
    _git(repo, "push", "-q", str(bare), "main")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "feature work")

    def rev(where: Path, ref: str) -> str:
        return subprocess.run([GIT, "-C", str(where), "rev-parse", ref], capture_output=True, text=True).stdout

    _git(repo, "push", "-q", str(bare), "feature:heads/main")
    assert rev(bare, "main") == rev(repo, "feature")  # `heads/main` named refs/heads/main on the remote
    _git(repo, "branch", "-q", "side", "main")
    _git(repo, "checkout", "-q", "-B", "side", "feature")
    assert rev(repo, "side") == rev(repo, "feature")  # `checkout -B` reset an existing branch


@needs_git
def test_round2_pull_of_main_on_a_feature_branch_suggests_fetch_and_merge(repo, tmp_path):
    for command in ("git pull origin main", "git merge main", "git rebase main"):
        d = run(command, no_click(tmp_path), repo)
        assert d.block and "git fetch origin" in d.reason and "git merge origin/main" in d.reason, command
        assert "Merge into main" not in d.reason and "command to type" in d.reason
    d = run("git push origin feature:main", no_click(tmp_path), repo)
    assert d.block and "Merge into main" in d.reason  # a push into main still asks for the click


@needs_git
def test_round2_head_push_after_a_merge_needs_the_merged_branch_checked_out(repo, tmp_path):
    main_tree = tmp_path / "space dir"
    root = project(tmp_path)
    t = clicked(tmp_path)
    assert run("git merge feature", t, root, cwd=main_tree).allow
    assert run("git push origin HEAD:main", t, root, cwd=repo).block  # HEAD is feature, not the merged main
    assert run("git push origin HEAD:main", t, root, cwd=main_tree).allow
    assert [u["kind"] for u in used(root)] == ["merge", "push"]


# --- after a click: only the plain shapes run ---------------------------------------------------------------------


@needs_git
def test_merge_on_the_clicked_branch_is_allowed_in_a_real_repo(repo, tmp_path):
    main_tree = tmp_path / "space dir"
    root = project(tmp_path)
    d = run("git merge --no-ff feature", clicked(tmp_path), root, cwd=main_tree)
    assert d.allow and not d.block
    assert used(root)[0]["kind"] == "merge" and used(root)[0]["target"] == "main"


@needs_git
def test_merge_on_a_feature_branch_after_the_click_is_not_a_merge_into_main(repo, tmp_path):
    # `git merge other` on feature does not touch main at all; `git merge main` does, and is not an allowed shape
    root = project(tmp_path)
    assert run("git merge other", clicked(tmp_path), root, cwd=repo) is None
    d = run("git merge main", clicked(tmp_path), root, cwd=repo)
    assert d.block and "not one of them" in d.reason


@needs_git
def test_chained_switch_and_merge_stays_blocked_after_the_click(repo, tmp_path):
    root = project(tmp_path)
    d = run("git switch main && git merge feature", clicked(tmp_path), root, cwd=repo)
    assert d.block and not d.allow
    assert used(root) == []


@pytest.mark.parametrize("command", ["git push origin main", "git push main", "git push origin HEAD:main",
                                     "gh pr merge", "gh pr merge 12", "gh pr merge 12 --squash --delete-branch",
                                     "gh pr merge https://github.com/o/r/pull/3 --rebase"])
def test_allowed_shapes_after_a_click(tmp_path, on_branch, command):
    on_branch["name"] = "feature/x"
    root = project(tmp_path)
    d = run(command, clicked(tmp_path), root)
    assert d.allow and not d.block, command
    assert len(used(root)) == 1 and used(root)[0]["command"] == command


@pytest.mark.parametrize("command", [
    "git push --force origin main", "git push -f origin main", "git push --force-with-lease origin main",
    "git push origin :main", "git push origin --delete main", "git push -d origin main", "git push --mirror origin",
    "git push --all origin", "git push --prune origin main", "git push origin +feature:main", "git push origin +HEAD:main",
    "git push origin feature:main", "git push upstream main", "git push -u origin main", "git push origin main master",
    "git merge -X theirs feature", "git merge a b", "git merge", "git reset --hard feature", "git branch -f main x",
    "git update-ref refs/heads/main x", "git fetch . feature:main", "gh pr merge 3 --admin", "gh pr merge 3 --squash --merge",
    "gh api -X PUT repos/o/r/pulls/1/merge", "git -C ../x merge feature", "git -c alias.m=merge m x",
    "bash -c 'git push origin main'", "git.exe push origin main",
])
def test_other_shapes_stay_blocked_after_a_click(tmp_path, on_branch, command):
    root = project(tmp_path)
    d = run(command, clicked(tmp_path), root)
    assert d.block and not d.allow, command
    assert used(root) == []


@pytest.mark.parametrize("command", [
    "git switch main && git merge zavisha/upgrade", "git merge zavisha/upgrade; git push origin main",
    "git merge zavisha/upgrade || echo failed", "git push origin main | tee log", "git push origin main > out.txt",
    "git merge $(git branch --show-current)", "git merge $branch", "git merge `echo x`", "git merge x\necho hi",
    "cd ../other && git merge zavisha/upgrade", "& git push origin main",
])
def test_a_chained_command_blocks(tmp_path, on_branch, command):
    root = project(tmp_path)
    d = run(command, clicked(tmp_path), root)
    assert d.block and not d.allow
    assert used(root) == []


# --- the click --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("command", ["git merge zavisha/upgrade", "git push origin main", "gh pr merge 12 --squash"])
def test_blocked_without_a_click(tmp_path, on_branch, command):
    root = project(tmp_path)
    d = run(command, no_click(tmp_path), root)
    assert d.block and not d.allow
    assert "Merge into main" in d.reason and "command to type" in d.reason
    assert used(root) == []


@pytest.mark.parametrize("label", ["Merge into main", "Scal do main", "Scal do main (zalecane)", "Merge into main: zavisha/upgrade"])
def test_english_and_polish_labels(tmp_path, on_branch, label):
    root = project(tmp_path)
    assert run("git merge zavisha/upgrade", clicked(tmp_path, label), root).allow


def test_the_click_is_used_once(tmp_path, on_branch):
    root = project(tmp_path)
    t = clicked(tmp_path)
    assert run("gh pr merge 3", t, root).allow
    second = run("gh pr merge 3", t, root)
    assert second.block and "already used" in second.reason
    assert run("git push origin main", t, root).block  # a push after a PR merge is not part of the click
    assert len(used(root)) == 1


def test_one_merge_then_one_push_of_the_same_branch(tmp_path, on_branch):
    root = project(tmp_path)
    t = clicked(tmp_path)
    assert run("git merge zavisha/upgrade", t, root).allow
    assert run("git push origin master", t, root).block  # another branch
    assert run("git push origin main", t, root).allow
    assert run("git push origin main", t, root).block
    assert run("git merge zavisha/upgrade", t, root).block
    assert [u["kind"] for u in used(root)] == ["merge", "push"]


def test_push_first_then_merge_is_not_allowed(tmp_path, on_branch):
    root = project(tmp_path)
    t = clicked(tmp_path)
    assert run("git push origin main", t, root).allow
    assert run("git merge zavisha/upgrade", t, root).block


def test_the_push_after_the_merge_must_come_within_ten_minutes(tmp_path, on_branch):
    root = project(tmp_path)
    t = clicked(tmp_path)
    old = (datetime.now(timezone.utc) - timedelta(minutes=11)).isoformat(timespec="seconds")
    (root / CLICKS_FILE).parent.mkdir(parents=True)
    (root / CLICKS_FILE).write_text(json.dumps({"tool_use_id": "toolu_m", "target": "main", "kind": "merge",
                                                "command": "git merge x", "time": old}) + "\n", encoding="utf-8")
    assert run("git push origin main", t, root).block


def test_a_user_message_between_merge_and_push_blocks_the_push(tmp_path, on_branch):
    root = project(tmp_path)
    assert run("git merge zavisha/upgrade", clicked(tmp_path), root).allow
    assert run("git push origin main", clicked(tmp_path, after=[typed("wait")]), root).block


def test_same_click_in_parallel_calls_allows_only_one(tmp_path, on_branch):
    from concurrent.futures import ThreadPoolExecutor

    root = project(tmp_path)
    t = clicked(tmp_path)
    with ThreadPoolExecutor(max_workers=8) as pool:
        decisions = list(pool.map(lambda _: run("gh pr merge 3", t, root), range(8)))
    assert sum(d.allow for d in decisions) == 1


@pytest.mark.parametrize("message", [typed("wait"), typed_list("no, stop"), queued("do not merge")])
def test_a_typed_message_after_the_click_blocks(tmp_path, on_branch, message):
    root = project(tmp_path)
    d = run("git merge zavisha/upgrade", clicked(tmp_path, after=[*other_tool("toolu_2"), message]), root)
    assert d.block and not d.allow
    assert used(root) == []


@pytest.mark.parametrize("name", ["Write", "Edit"])
def test_a_file_edit_after_the_click_blocks(tmp_path, on_branch, name):
    root = project(tmp_path)
    assert run("git merge zavisha/upgrade", clicked(tmp_path, after=other_tool("toolu_2", name)), root).block


def test_other_tools_after_the_click_do_not_matter(tmp_path, on_branch):
    root = project(tmp_path)
    t = clicked(tmp_path, after=[*other_tool("toolu_2", "Bash"), meta(), *other_tool("toolu_3", "Read")])
    assert run("git merge zavisha/upgrade", t, root).allow


def test_a_click_on_approve_does_not_allow_a_merge(tmp_path, on_branch):
    root = project(tmp_path)
    t = str(write_transcript(tmp_path, [ask("toolu_a", "Approve knowledge/product.md?", ("Approve knowledge/product.md",)),
                                        answer("toolu_a", "Approve knowledge/product.md", "Approve knowledge/product.md?")]))
    d = run("git merge zavisha/upgrade", t, root)
    assert d.block and not d.allow
    assert used(root) == []


@pytest.mark.parametrize("label", ["Leave the branch", "Merge into maintenance", "Merge into", "merge into main",
                                   "Merge into mainline", "Merge into main/x"])
def test_other_or_lookalike_labels_do_not_allow(tmp_path, on_branch, label):
    root = project(tmp_path)
    assert run("git merge zavisha/upgrade", clicked(tmp_path, label), root).block


def test_free_text_equal_to_the_merge_label_does_not_count(tmp_path, on_branch):
    root = project(tmp_path)
    t = str(write_transcript(tmp_path, [ask("toolu_m", QUESTION, ("Leave the branch",)),
                                        answer("toolu_m", "Merge into main", QUESTION)]))
    assert run("git merge zavisha/upgrade", t, root).block


def test_a_merge_to_master_after_a_main_click_is_blocked(tmp_path, on_branch):
    root = project(tmp_path)
    t = clicked(tmp_path)
    d = run("git push origin master", t, root)
    assert d.block and "Merge into master" in d.reason
    on_branch["name"] = "master"
    assert run("git merge zavisha/upgrade", t, root).block
    assert used(root) == []
    t2 = clicked(tmp_path, "Merge into master")
    assert run("git push origin main", t2, root).block
    assert run("git merge zavisha/upgrade", t2, root).allow


def test_merge_needs_the_clicked_branch_checked_out(tmp_path, on_branch):
    root = project(tmp_path)
    on_branch["name"] = None  # unknown: touches main, but the merge needs main checked out
    assert run("git merge zavisha/upgrade", clicked(tmp_path), root).block
    on_branch["name"] = "feature/x"  # a merge into the feature branch does not touch main at all
    assert run("git merge zavisha/upgrade", clicked(tmp_path), root) is None
    assert used(root) == []


# --- errors -------------------------------------------------------------------------------------------------------


def assert_unchecked(d) -> None:
    assert d.block and not d.allow
    assert "could not be checked" in d.reason and "command to type" in d.reason


def test_every_transcript_error_blocks(tmp_path, on_branch):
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
    assert_unchecked(run(command, clicked(tmp_path, after=[{"type": "user", "content": "odd"}]), root))
    not_object = Path(clicked(tmp_path))
    not_object.write_bytes(not_object.read_bytes() + b"[1, 2]\n")
    assert_unchecked(run(command, str(not_object), root))
    folder = tmp_path / "a-folder.jsonl"
    folder.mkdir()
    assert_unchecked(run(command, str(folder), root))
    assert used(root) == []


def test_a_broken_used_clicks_file_blocks(tmp_path, on_branch):
    root = project(tmp_path)
    (root / CLICKS_FILE).parent.mkdir(parents=True)
    (root / CLICKS_FILE).write_text("garbage\n", encoding="utf-8")
    assert_unchecked(run("git merge zavisha/upgrade", clicked(tmp_path), root))


def test_an_internal_error_blocks_a_merge(tmp_path, on_branch, monkeypatch):
    root = project(tmp_path)

    def boom(*_a, **_k):
        raise RuntimeError("boom")

    monkeypatch.setattr(merge_click, "latest_click", boom)
    assert_unchecked(run("git merge zavisha/upgrade", clicked(tmp_path), root))
    monkeypatch.setattr(merge_click, "find_touches", boom)
    assert_unchecked(run("git status", clicked(tmp_path), root))
    assert run("ls -la", clicked(tmp_path), root) is None


# --- units --------------------------------------------------------------------------------------------------------


def test_unknown_branch_counts_and_either_click_fits_a_pr_merge(tmp_path, on_branch):
    on_branch["name"] = None
    assert [t.targets for t in find_touches("git merge x", Path("."))] == [ANY]
    root = project(tmp_path)
    assert run("gh pr merge 4", clicked(tmp_path, "Merge into master"), root).allow


def test_allowed_shape_unit():
    assert allowed_shape("git merge --no-ff --no-edit feature") == ("merge", None)
    assert allowed_shape('git push origin "HEAD:master"') == ("push", "master")
    assert allowed_shape("gh pr merge 3 --merge") == ("gh", None)
    for c in ("git merge main", "git push origin main:main", "git push", "gh pr merge 3 4", "git merge x && y"):
        assert allowed_shape(c) is None, c


def test_is_plain():
    assert is_plain("git merge zavisha/upgrade")
    assert is_plain('git push origin "HEAD:main"')
    for c in ("git merge a && x", "git merge a\u201d", "git merge a\tb", "git merge (x)", "git merge $x", 'git merge "a'):
        assert not is_plain(c), c


def test_mentions_merge():
    assert mentions_merge('{"command": "git push origin main"}')
    assert mentions_merge("GH pr merge 3")
    assert not mentions_merge("git status")


# --- wired into the guard -----------------------------------------------------------------------------------------


@pytest.mark.parametrize("tool", ["Bash", "PowerShell"])
def test_guard_blocks_and_allows_through_the_click(tmp_path, on_branch, tool):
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


@needs_git
def test_real_git_branch_detection(repo, tmp_path):
    assert merge_click.current_branch(repo) == "feature"
    assert merge_click.current_branch(tmp_path / "space dir") == "main"
    assert merge_click.current_branch(tmp_path / "not-a-repo") is None


def test_hook_fails_closed_for_a_merge_when_decide_raises_or_input_is_broken(monkeypatch, zavisha_project):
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
