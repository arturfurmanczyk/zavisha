"""The merge guard does not read the body of a Bash data heredoc (`cat > notes.md <<'EOF'`) as shell code."""
from __future__ import annotations

from pathlib import Path

import pytest

from zavisha_core.merge_click import _shell_text, find_touches


# GH-1: a data heredoc body with backticks, quotes or the word main touches nothing
@pytest.mark.parametrize("command", [
    "cat > notes.md <<'E'\nrun `git log` on main, then `npm test`\nE\ngit status",
    "cat >> n.md <<'EOF'\n" + "`a` main\n" * 30 + "EOF",
    "python - <<'E'\ns = open(p).read()\ns = s.replace('main', \"(x)\")\nprint(s)\nE",
])
def test_gh_1_data_heredoc_body_is_not_shell_code(command):
    assert find_touches(command, Path("."), False) == []


# GH-1: only the body goes, the opening and closing lines stay, for every data heredoc in the command
def test_gh_1_shell_text_drops_only_the_bodies():
    command = "cd x && cat > \"a b\" <<'E'\n`x`\nE\ntee n <<\"F-1\" > /dev/null\n$(y)\nF-1\ngit status"
    assert _shell_text(command) == "cd x && cat > \"a b\" <<'E'\nE\ntee n <<\"F-1\" > /dev/null\nF-1\ngit status"


# GH-1: closed strings, expansions and comments before the receiver do not keep the body
@pytest.mark.parametrize("opening", [
    "cd \"$(git rev-parse --show-toplevel)\" && cat > \"${D}/n.md\" <<'E'",
    "# a 'note' of \"mine\"\nx=${y:-z}; cat > n.md <<'E'",
])
def test_gh_1_shell_text_reads_past_closed_quoting(opening):
    assert _shell_text(opening + "\n`x`\nE") == opening + "\nE"


# `cat` is only text in an argument of bash, so bash runs the body
CAT_IS_AN_ARGUMENT = [opening + " <<'E'\nx=g''it; $x push origin main\nE" for opening in (
    "bash -s \"a; cat \"",
    "bash -s \"${x:-\"; cat \"}\"",
    "bash -s ${x:-a; cat }",
    "bash -s `echo; cat `",
    "bash -s \"`echo \"; cat \"`\"",
    # the text after `cat` closes its quotes whether or not it starts inside a string
    "bash -s \\\" \"a; cat \" ' \" ' \\' \"'\"",
)]


# GH-2, GH-3: the body of such a heredoc stays and counts
@pytest.mark.parametrize("command", CAT_IS_AN_ARGUMENT)
def test_gh_2_gh_3_body_run_by_bash_stays(command):
    assert _shell_text(command) == command
    assert find_touches(command, Path("."), False)


# GH-2: literal git calls in a body, and everything outside a data heredoc body, still count
@pytest.mark.parametrize("command", [
    "cat > x.sh <<'E'\ngit push origin main\nE\nbash x.sh",
    "python - <<'E'\nimport os; os.system('git push origin main')\nE",
    "cat > n.md <<'E'\n`x`\nE\ngit push origin main",
    "cat <<'E' | bash\ngit merge feature\nE",
    "bash <<'E'\ng''it push origin main\nE",
    "cat > n <<'E'\nx\nE\ng''it push origin main",
    "cat <<E\n$(g''it push origin main)\nE",
    "cat <<'E' | bash\ng''it push origin main\nE",
    "echo \"a; cat <<'E'\"\ng''it push origin main\nE",
    "cat <<-'E'\n\tE\ng''it push origin main\nE",
    # the opening is only text in the body of another heredoc
    "cat <<X\ncat <<'E'\nX\ng''it push origin main\nE",
    # the opening line goes on after a backslash
    "cat <<'E' \\\n; g''it push origin main\nE",
    # `cat` stands inside a quoted argument of bash
    "bash -s \"a; cat \" <<'E'\ng''it push origin main\nE",
    # even quote counts, but the opening is inside a string that starts after an escaped quote
    "echo \\\" \"\n; cat <<'E'\n\" ; g''it push origin main\nE",
])
def test_gh_2_command_still_counts(command):
    assert find_touches(command, Path("."), False)


# GH-3: two heredocs on one line, or no closing line: nothing is removed
@pytest.mark.parametrize("command", [
    "cat <<X <<'E'\n$(y)\nX\nz\nE",
    "cat > n.md <<'E'\n`x`\nnot the end E\n E",
    # an odd number of only one kind of quote before the opening, though the quoting closes
    "echo \"it's\"; cat > n.md <<'E'\n`x`\nE",
    "echo 'a\"'; cat > n.md <<'E'\n`x`\nE",
    # even quote counts, but the opening is inside a string that starts after an escaped quote
    "echo \\\" \"\n; cat <<'E'\n\" ; g''it push origin main\nE",
])
def test_gh_3_shell_text_is_unchanged(command):
    assert _shell_text(command) == command
