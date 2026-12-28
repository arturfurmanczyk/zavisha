"""Harmless git calls the merge guard used to stop (diagnosis of 2026-12-28), and what must stay blocked."""
import subprocess

import pytest

from zavisha_core.merge_click import find_touches


@pytest.fixture(scope="module")
def repos(tmp_path_factory):
    root = tmp_path_factory.mktemp("repos")
    for name in ("feature", "main", "other"):
        folder = root / name
        folder.mkdir()
        branch = "main" if name == "main" else "work"
        subprocess.run(["git", "init", "-q", "-b", branch], cwd=folder, check=True)
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q",
                        "--allow-empty", "-m", "x"], cwd=folder, check=True)
    return root


def _blocked(command, repos, on="feature", powershell=False):
    return bool(find_touches(command, repos / on, powershell))


# HG-1: git merge-tree only previews a merge; it moves no branch
@pytest.mark.parametrize("on", ["feature", "main"])
@pytest.mark.parametrize("command", [
    "git merge-tree --write-tree --name-only HEAD origin/main",
    "git -C ../other merge-tree --write-tree main work | tail -40; echo done",
])
def test_hg_1_merge_tree_is_a_preview(repos, on, command):
    assert not _blocked(command, repos, on)


@pytest.mark.parametrize("command", [
    "git merge-tree --write-tree HEAD x && git push origin main",
    "echo x | git merge-tree --stdin",
])
def test_hg_1_around_merge_tree_nothing_changes(repos, command):
    assert _blocked(command, repos)


BODY = "p='a.py'\ns=open(p).read()\nassert s.count(\"it's\")==1\nopen(p,'w').write(s)"


# HG-2: a data heredoc whose body names no git or gh does not make the other calls suspicious
@pytest.mark.parametrize("command", [
    f"python - <<'E'\n{BODY}\nE\ngit diff --stat",
    f"cd docs && python3 - <<'E'\n{BODY}\nE\ngit -C .. status --short .",
    f"node - <<\"E\"\n{BODY}\nE\ngit status",
    "cat >> notes.md <<'EOF'\n- `a` (`e2c94ba`): it's done, main read\nEOF\ngit status --short",
    "cat > a.py <<'E'\nx = \"it's\nE\npython a.py; git log --oneline -3",
])
def test_hg_2_data_without_git_is_ignored(repos, command):
    assert not _blocked(command, repos)


@pytest.mark.parametrize("command", [
    "python - <<'E'\nimport os; os.system('git push origin main')\nE\ngit status",
    "python - <<'E'\nimport os; os.system('g' + 'it push origin main')\nE\ngit status",
    "cat > x.sh <<'E'\ng''it push origin main\nE\nbash x.sh",
    "bash <<'E'\n$a$b push origin main\nE\ngit status",
    f"python - <<'E' < code.py\n{BODY}\nE\ngit status",
    f"python - <<E\n{BODY}\nE\ngit push origin main",
    f"python - <<'E'\n{BODY}\nE\ngit push origin main",
    f"python - <<'E'\n{BODY}\nE\ngit switch main; git merge work",
    f"{{ cat <<'E'\n{BODY}\nE\n}} | bash; git status",
    f"{{ python - <<'E'\n{BODY}\nE\n}} | bash; git status",
    "git log --format=%B -1 | python -",
    "python - < code.py; git status",
    "export P='git push origin main'; python - <<'E'\nimport os;os.system(os.environ['P'])\nE",
    "printf 'git push origin main' > c.txt; python - <<'E'\nimport os;os.system(open('c.txt').read())\nE",
    "echo 'git push origin main' > c.txt; python - <<'E'\nprint(1)\nE\nbash c.txt",
    "python - <<'E'\nimport os;os.system('g' 'it push origin main')\nE\ngit status",
    "bash -s \"a; cat \" <<'E'\n$a push\nE\ngit status",
    f"python - <<'E'\n{BODY}\nE \ngit push origin main\nE",
    f"python - <<'E'\n{BODY}\nE\r\n$a push origin main\nE\ngit status",
])
def test_hg_2_what_could_run_git_stays_blocked(repos, command):
    assert _blocked(command, repos)


# HG-3: `git -C <folder>` is judged by the branch checked out in that folder
@pytest.mark.parametrize("command", [
    "git -C {root}/other merge --no-ff --no-edit claude/x",
    'git -C "{root}/other" merge --no-ff --no-edit claude/x',
])
@pytest.mark.parametrize("on", ["feature", "main"])
@pytest.mark.parametrize("powershell", [False, True])
def test_hg_3_a_merge_into_a_work_branch_elsewhere_is_allowed(repos, command, on, powershell):
    assert not _blocked(command.format(root=repos.as_posix()), repos, on, powershell)


@pytest.mark.parametrize("command", [
    "git -C {root}/main merge x",
    "git -C ../main merge x",
    "git -C ../missing merge x",
    "git -C ../other -C ../main merge x",
    "git -C ../other --git-dir=../main/.git merge x",
    "git --git-dir ../other/.git merge x",
    "git -C ../other push origin HEAD:main",
    "git -C ../other push origin main",
    "git -C ../other -c push.default=upstream push",
    "git -C ../other switch main; git -C ../other merge x",
    "cd ../main; git -C . merge x",
    "GIT_DIR=../main/.git git -C ../other merge x",
    "git -C ../other,merge push origin",
    "git -C $D merge x",
    "git -C ~/other merge x",
    "git -C ../oth* merge x",
    "for d in a b; do git -C ../other merge x; git -C ../other switch main; done",
])
@pytest.mark.parametrize("powershell", [False, True])
def test_hg_3_main_or_an_unclear_folder_stays_blocked(repos, command, powershell):
    assert _blocked(command.format(root=repos.as_posix()), repos, "feature", powershell)


# the folder or its branch changes in the same command, so only a merge that is the whole command is judged
@pytest.mark.parametrize("command", [
    "if cd ../main; then git -C . merge x; fi", "if true; then cd ../main; fi; git -C . merge x",
    "while cd ../main; do git -C . merge x; done", "! cd ../main; git -C . merge x",
    "builtin cd ../main; git -C . merge x", "eval cd ../main; git -C . merge x", "time -p cd ../main; git -C . merge x",
    "env -C ../main git -C . merge x", "trap 'cd ../main' DEBUG; git -C . merge x", ". ./s.sh; git -C . merge x",
    "bash -c 'if cd ../main; then git -C . merge x; fi'", "cd..; git -C . merge x",
    "Set-Alias z Set-Location; z ../main; git -C . merge x", "Start-Process git '-C . merge x' -Working ../main",
    "pwsh -wd ../main -c 'git -C . merge x'", "mv ../other ../o2; mv ../main ../other; git -C ../other merge x",
    "git -C ../other bisect start; git -C ../other bisect reset main; git -C ../other reset --hard HEAD~1",
    "echo 'ref: refs/heads/main' > ../other/.git/HEAD; git -C ../other reset --hard HEAD~1",
    "git -C ../other push origin :", "git -C ../other push", "git -C ../other merge x; git -C ../other push",
    "git -C //server/share merge x", "git -C ../other merge x &",
])
@pytest.mark.parametrize("powershell", [False, True])
def test_hg_3_only_a_merge_that_is_the_whole_command(repos, command, powershell):
    assert _blocked(command, repos, "feature", powershell)


def test_hg_3_powershell_does_not_read_a_git_bash_path(repos):
    folder = (repos / "other").as_posix()
    if folder[1:2] != ":":
        pytest.skip("a drive letter exists only on Windows")
    command = f"git -C /{folder[0].lower()}{folder[2:]} merge x"
    assert not _blocked(command, repos) and _blocked(command, repos, powershell=True)


# HG-5: plain calls that change main without naming it, or in a folder reached through a shell keyword
@pytest.mark.parametrize("command", [
    "git push origin :", "git push origin +:", "git push origin 'refs/heads/*'", "git push origin 'refs/*:refs/*'",
    "git bisect start; git bisect reset main; git reset --hard HEAD~1", "git stash branch x; git merge y",
    "if cd ../main; then git merge x; fi", "env -C ../main git merge x", "cd..; git merge x",
])
@pytest.mark.parametrize("powershell", [False, True])
def test_hg_5_main_changes_without_its_name(repos, command, powershell):
    assert _blocked(command, repos, "feature", powershell)


def test_hg_5_tags_and_a_plain_bisect_stay_allowed(repos):
    assert not _blocked("git push origin 'refs/tags/*'", repos) and not _blocked("git bisect log; git merge y", repos)


PUSH = "git push origin main"
MESSAGE = "S7: it's done, see `git push origin main`\n\nCo-Authored-By: x"


# HG-4: a commit message from a quoted heredoc is data also inside a longer command
@pytest.mark.parametrize("command", [
    f"git add -u && git commit -q -F - <<'E'\n{MESSAGE}\nE\ngit status --short; git log --oneline -2",
    f"git add README.md docs; git commit -q --amend --file=- <<'E'\n{MESSAGE}\nE\ngit log --oneline -1",
])
def test_hg_4_a_chained_commit_message_is_data(repos, command):
    assert not _blocked(command, repos)


@pytest.mark.parametrize("command", [
    f"git commit -q -F - <<'E'\n{MESSAGE}\nE\ngit push origin main",
    f"git commit -q -F - <<'E' && git push origin main\n{MESSAGE}\nE",
    f"git commit -q -F - <<'E' | bash\n{MESSAGE}\nE",
    "git commit -q -F - <<E\n$(git push origin main)\nE\ngit status",
    f"git commit -q -F - <<'E'\n{MESSAGE}\nE\r\ngit push origin main\nE",  # Git Bash ends the heredoc at `E\r`
    f"git commit -q -F - <<'E'\n{MESSAGE}\rE\ngit push origin main\nE",
    f"bash -c \"x; git commit -F - \" <<'E'\n{MESSAGE}\nE\ngit status",
    f"echo a # git commit -F - <<'E'\ngit push origin main\nE",
    f"git commit -F - \\\n; bash <<'E'\ngit push origin main\nE",
    f"git push -F - <<'E'\n{MESSAGE}\nE\ngit status",
    f"((git commit -F - <<'E'\n))\n{PUSH}\nE",
    f"echo $((git commit -F - <<'E'\n))\n{PUSH}\nE",
    f"x=(git commit -F - <<'E'\nfix\n{PUSH}\nE",
    f"(( 1; git commit -F - <<'E'\n))\n{PUSH}\nE",
    f"(( 1; cat <<'X'\nX\ngit commit -F - <<'E'\n))\n{PUSH}\nE",
    f"echo $[ 1; git commit -F - <<'E'\n]\n{PUSH}\nE",
    f"echo \"\ngit commit -F - <<'E'\n\"; {PUSH}; echo \"\nE\n\"",
    f"git commit --allow-empty -F - <<'E'\n{PUSH}\nE\nbash .git/COMMIT_EDITMSG",
    f"git commit --allow-empty -F - <<'E'\n{PUSH}\nE\neval \"$(git log -1 --format=%B)\"",
    f"git commit --allow-empty -F - <<'E'\n{PUSH}\nE\n$(git log -1 --format=%B)",
    f"git commit --allow-empty -F - <<'E'\n{PUSH}\nE\ngit show -s --format=%B > z; sh z",
    f"git commit --allow-empty -F - <<'E'\n{PUSH}\nE\ngit show -s --format=%B | sh",
    f"export GIT_EDITOR=bash; git commit --allow-empty -e -F - <<'E'\n{PUSH}\nE",
    f"git commit --allow-empty -e -F - <<'E'\n{PUSH}\nE\ngit status",
    f"function git {{ sh /dev/stdin; }}; git commit -F - <<'E'\n{PUSH}\nE",
    f"alias git=bash; git commit -F - <<'E'\n{PUSH}\nE",
    f"if true; then git commit -F - <<'E'\n{PUSH}\nE\nfi",
])
def test_hg_4_everything_else_stays_blocked(repos, command):
    assert _blocked(command, repos)


# HG-6: found by the second review
READ_BACK = "git commit --allow-empty -F - <<'E'\n{}\nE\n{}"
CODE = "import os;os.system('git push origin main')"


@pytest.mark.parametrize("command", [
    *(READ_BACK.format(PUSH, x) for x in (
        "git log -1 --format=%B | sed e", "git log -1 --format=%B | head -1 | sed -n 1e",
        "git log -1 --format=%B | tee z.txt; sed e z.txt", "sed e .g*/COMMIT_EDITMSG")),
    *(READ_BACK.format(CODE, x) for x in (
        "git log -1 --format=%B | tee z.py; python z.py", "git log -1 --format=%B --output=z.py; python z.py",
        "git log -1 --format=%B --outpu=z.py", "git log -1 --format=%B | python -W ignore",
        "git log -1 --format=%B | uv run --no-project -", "python .g*/COMMIT_EDITMSG")),
    "python - <<'E'\nimport pydoc\npydoc.pipepager('','g' 'it push origin main')\nE\ngit status",
    "cat > m.py <<'E'\nimport os\nos.system('g' 'it push origin main')\nE\npython - <<'E'\nimport m\nE\ngit status",
])
def test_hg_6_a_message_or_code_is_not_run_later(repos, command):
    assert _blocked(command, repos, "feature")


@pytest.mark.parametrize("command", [
    "cat > .git/HEAD <<'E'\nref: refs/heads/main\nE\ngit push origin",
    "tee .git/HEAD <<'E'\nref: refs/heads/main\nE\ngit push",
    "echo 'ref: refs/heads/main' > .git/HEAD; git push origin",
    "echo 'ref: refs/heads/main' > .git/HEAD; git reset --hard HEAD~1",
    "cp ../main/.git/HEAD .git/HEAD; git merge x", "Set-Content .git\\HEAD 'ref: refs/heads/main'; git merge x",
    "git push origin 'refs/tags/m*:refs/heads/m*'", "git push origin HEAD:mai{n..n}",
    "pwsh -wd ../main -c 'git merge x'", "Start-Process git 'merge x' -Working ../main",
    "env -u A -C ../main git merge x", "env -iC ../main git merge x", "env --chdir=../main git merge x",
])
@pytest.mark.parametrize("powershell", [False, True])
def test_hg_6_main_changes_by_another_way(repos, command, powershell):
    assert _blocked(command, repos, "feature", powershell)


@pytest.mark.parametrize("command", [
    "cat .git/HEAD; git push origin work", "env FOO=1 git -C ../other status; git push origin work",
    "env LC_ALL=C grep -C3 foo f; git push origin work", "git push origin 'refs/tags/v*:refs/tags/v*'",
    f"git add -A; git commit -q -F - <<'E'\nstop {PUSH}\nE\ngit status --short | head -3; git log --oneline -1",
])
def test_hg_6_ordinary_commands_pass(repos, command):
    assert not _blocked(command, repos, "feature")
