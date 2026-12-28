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
    "git -C ../other rebase x",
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
    "cd ..; git -C other merge x",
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
])
def test_hg_4_everything_else_stays_blocked(repos, command):
    assert _blocked(command, repos)
