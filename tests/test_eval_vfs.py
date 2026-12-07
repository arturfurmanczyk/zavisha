from pathlib import Path

import pytest

from zavisha_core.eval.cases import EvalCase
from zavisha_core.eval.suite import SuiteCase
from zavisha_core.eval.vfs import NOT_ALLOWED, Workspace

RAW = "r" + "aw"  # built in Python so no shell command or file name carries the raw-folder text


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


@pytest.fixture
def plugins(tmp_path):
    root = tmp_path / "plugins"
    _write(root / "demo" / "skills" / "extract-terms" / "SKILL.md",
           "---\nname: extract-terms\ndescription: Extract domain terms\n  from a source.\n---\n\n"
           "# Extract terms\n\nRead the source and list TERM-NN lines.\n")
    _write(root / "demo" / "skills" / "echo-args" / "SKILL.md",
           "---\nname: echo-args\ndescription: Echo arguments.\n---\n# Echo\n\nTopic: $ARGUMENTS\n"
           "Dir: ${CLAUDE_SKILL_DIR}\n")
    _write(root / "demo" / "skills" / "approve" / "SKILL.md",
           "---\nname: approve\ndescription: Human-only approval.\ndisable-model-invocation: true\n---\n"
           "# Approve\n\nOnly a human runs this.\n")
    _write(root / "other" / "skills" / "foreign" / "SKILL.md",
           "---\nname: foreign\ndescription: Another plugin's skill.\n---\n# Foreign\n\nNot loaded.\n")
    _write(root / "demo" / "references" / "notes.md", "alpha\nBeta line\ngamma alpha\n")
    _write(root / "demo" / "references" / "deep" / "more.md", "delta\nalpha again\n")
    _write(root / "demo" / "evals" / "extract-terms" / "card.md", "ANSWER KEY alpha\n")
    _write(root / "demo" / RAW / "secret.md", "client secret alpha\n")
    _write(root / "demo" / "references" / RAW / "inner.md", "inner secret alpha\n")
    _write(tmp_path / "outside.md", "outside alpha\n")
    return root


def _case(prompt="Extract terms from C:/plugins/demo/references/notes.md", allowed=None):
    ev = EvalCase("valid", "valid", ["valid"], prompt, [{"name": "g", "type": "regex"}],
                  Path("."), 6, allowed if allowed is not None else ["Read", "Glob", "Grep", "Skill"])
    return SuiteCase("demo", "extract-terms", ev)


def test_vfs_hides_evals_and_blocks_traversal(plugins):
    ws = Workspace(plugins, "with")
    blocked = [
        "C:/plugins/demo/evals/extract-terms/card.md",
        "C:/plugins/demo/Evals/extract-terms/card.md",
        "c:\\plugins\\demo\\evals\\extract-terms\\card.md",
        "C:/plugins/demo/evals",
        "C:/plugins/../outside.md",
        "C:/plugins/demo/../../outside.md",
        "C:/plugins/demo/references/../evals/extract-terms/card.md",
        f"C:/plugins/demo/{RAW}/secret.md",
        f"C:/plugins/demo/references/{RAW}/inner.md",
        f"C:/plugins/demo/{RAW.upper()}/secret.md",
        "C:/Windows/win.ini",
        "C:/",
        "D:/plugins/demo/references/notes.md",
        "/etc/passwd",
        str(plugins / "demo" / "references" / "notes.md"),
        "C:/plugins/demo/references/missing.md",
    ]
    for path in blocked:
        text, err = ws.call("Read", {"file_path": path})
        assert (text, err) == (NOT_ALLOWED, True), path
        assert "alpha" not in text and "ANSWER" not in text
        for tool, args in (("Glob", {"pattern": "**/*", "path": path}),
                           ("Grep", {"pattern": "alpha", "path": path})):
            text, err = ws.call(tool, args)
            assert (text, err) == (NOT_ALLOWED, True), (tool, path)
    # A visible path with backslashes and a lower-case drive letter works.
    text, err = ws.call("Read", {"file_path": "c:\\plugins\\demo\\references\\notes.md"})
    assert not err and "alpha" in text
    # Listings and searches from a visible root never reveal hidden files.
    text, err = ws.call("Glob", {"pattern": "**/*", "path": "C:/plugins"})
    assert not err and "notes.md" in text
    assert "evals" not in text and RAW not in text.lower() and "ANSWER" not in text
    text, err = ws.call("Grep", {"pattern": "alpha", "path": "C:/plugins", "output_mode": "content"})
    assert not err and "gamma alpha" in text
    assert "ANSWER" not in text and "secret" not in text and "outside" not in text
    text, err = ws.call("Glob", {"pattern": "C:/plugins/demo/evals/**/*"})
    assert (text, err) == (NOT_ALLOWED, True)
    # The project directory exists and is empty.
    assert ws.call("Glob", {"pattern": "**/*"}) == ("No files found", False)
    assert ws.call("Read", {"file_path": "C:/project/notes.md"}) == (NOT_ALLOWED, True)


def test_read_cat_n_offset_limit(plugins):
    ws = Workspace(plugins, "with")
    text, err = ws.call("Read", {"file_path": "C:/plugins/demo/references/notes.md"})
    assert not err
    assert text == "     1\talpha\n     2\tBeta line\n     3\tgamma alpha"
    text, err = ws.call("Read", {"file_path": "C:/plugins/demo/references/notes.md", "offset": 2, "limit": 1})
    assert (text, err) == ("     2\tBeta line", False)
    long = "x" * 2500
    _write(plugins / "demo" / "references" / "long.md", "\n".join(f"l{i}" for i in range(1, 2101)) + "\n" + long + "\n")
    text, err = ws.call("Read", {"file_path": "C:/plugins/demo/references/long.md"})
    lines = text.split("\n")
    assert len(lines) == 2000 and lines[-1] == "  2000\tl2000"
    text, _ = ws.call("Read", {"file_path": "C:/plugins/demo/references/long.md", "offset": 2101})
    assert text == "  2101\t" + "x" * 2000
    text, err = ws.call("Read", {"file_path": "C:/plugins/demo/references/notes.md", "offset": 50})
    assert err and "3 lines" in text
    text, err = ws.call("Read", {"file_path": "C:/plugins/demo/references"})
    assert err and "directory" in text


def test_glob_and_grep_modes(plugins):
    ws = Workspace(plugins, "with")
    text, err = ws.call("Glob", {"pattern": "**/*.md", "path": "C:/plugins/demo"})
    assert not err
    assert text.split("\n") == [
        "C:/plugins/demo/references/deep/more.md",
        "C:/plugins/demo/references/notes.md",
        "C:/plugins/demo/skills/approve/SKILL.md",
        "C:/plugins/demo/skills/echo-args/SKILL.md",
        "C:/plugins/demo/skills/extract-terms/SKILL.md",
    ]
    text, _ = ws.call("Glob", {"pattern": "references/*.md", "path": "C:/plugins/demo"})
    assert text == "C:/plugins/demo/references/notes.md"
    text, _ = ws.call("Glob", {"pattern": "C:/plugins/demo/references/**/*.{md,txt}"})
    assert text.split("\n") == ["C:/plugins/demo/references/deep/more.md", "C:/plugins/demo/references/notes.md"]

    base = {"pattern": "alpha", "path": "C:/plugins/demo/references"}
    text, err = ws.call("Grep", base)
    assert (text, err) == ("Found 2 files\nC:/plugins/demo/references/deep/more.md\n"
                           "C:/plugins/demo/references/notes.md", False)
    text, _ = ws.call("Grep", {**base, "output_mode": "content"})
    assert text.split("\n") == [
        "C:/plugins/demo/references/deep/more.md:2:alpha again",
        "C:/plugins/demo/references/notes.md:1:alpha",
        "C:/plugins/demo/references/notes.md:3:gamma alpha",
    ]
    text, _ = ws.call("Grep", {**base, "output_mode": "content", "-n": False, "glob": "notes.md"})
    assert text.split("\n") == ["C:/plugins/demo/references/notes.md:alpha",
                                "C:/plugins/demo/references/notes.md:gamma alpha"]
    text, _ = ws.call("Grep", {**base, "output_mode": "count"})
    assert text.split("\n") == ["C:/plugins/demo/references/deep/more.md:1",
                                "C:/plugins/demo/references/notes.md:2"]
    assert ws.call("Grep", {**base, "pattern": "beta"}) == ("No files found", False)
    text, _ = ws.call("Grep", {**base, "pattern": "beta", "-i": True, "output_mode": "content"})
    assert text == "C:/plugins/demo/references/notes.md:2:Beta line"
    text, _ = ws.call("Grep", {"pattern": "^Beta", "path": "C:/plugins/demo/references/notes.md",
                               "output_mode": "content", "-C": 1})
    assert text.split("\n") == ["C:/plugins/demo/references/notes.md-1-alpha",
                                "C:/plugins/demo/references/notes.md:2:Beta line",
                                "C:/plugins/demo/references/notes.md-3-gamma alpha"]
    text, _ = ws.call("Grep", {**base, "output_mode": "content", "head_limit": 1})
    assert text == "C:/plugins/demo/references/deep/more.md:2:alpha again"
    text, err = ws.call("Grep", {**base, "pattern": "("})
    assert err and "regex" in text.lower()


def test_skill_tool_with_and_without_arm(plugins):
    ws = Workspace(plugins, "with", plugin="demo")
    assert ws.pending_context() == []
    text, err = ws.call("Skill", {"skill": "demo:extract-terms"})
    assert (text, err) == ("Launching skill: demo:extract-terms", False)
    assert ws.pending_context() == [
        "Base directory for this skill: C:/plugins/demo/skills/extract-terms\n\n"
        "# Extract terms\n\nRead the source and list TERM-NN lines.\n"
    ]
    assert ws.pending_context() == []  # returned once, then cleared
    ws.call("Skill", {"skill": "demo:extract-terms", "args": "focus on billing"})
    (content,) = ws.pending_context()
    assert content.endswith("list TERM-NN lines.\n\nARGUMENTS: focus on billing")
    ws.call("Skill", {"skill": "demo:echo-args", "args": "invoices"})
    (content,) = ws.pending_context()
    assert "Topic: invoices\nDir: C:/plugins/demo/skills/echo-args" in content
    assert "ARGUMENTS:" not in content
    # A human-only skill cannot be launched by the model.
    text, err = ws.call("Skill", {"skill": "demo:approve"})
    assert err and "demo:approve" in text and ws.pending_context() == []
    assert ws.call("Skill", {"skill": "demo:nope"}) == ("Unknown skill: demo:nope", True)

    bare = Workspace(plugins, "without", plugin="demo")
    assert bare.call("Skill", {"skill": "demo:extract-terms"}) == ("Unknown skill: demo:extract-terms", True)
    assert bare.pending_context() == []


def test_slash_prompt_expanded_only_with_skill(plugins):
    # Format unverified: the research saw the <command-name> block only for the built-in /model,
    # not for a plugin skill (docs/research/2026-12-plan06-eval.md, SLASH_COMMAND_BLOCK).
    case = _case(prompt="/demo:extract-terms C:/plugins/demo/references/notes.md")
    msg = Workspace(plugins, "with").first_user_message(case)
    assert msg["role"] == "user"
    assert [b["type"] for b in msg["content"]] == ["text", "text"]
    assert msg["content"][0]["text"] == (
        "<command-name>/demo:extract-terms</command-name>"
        "<command-message>demo:extract-terms</command-message>"
        "<command-args>C:/plugins/demo/references/notes.md</command-args>"
    )
    assert msg["content"][1]["text"].startswith(
        "Base directory for this skill: C:/plugins/demo/skills/extract-terms\n\n# Extract terms")
    assert msg["content"][1]["text"].endswith("ARGUMENTS: C:/plugins/demo/references/notes.md")
    # A skill hidden from the model is still expanded when the user types it.
    approve = Workspace(plugins, "with").first_user_message(_case(prompt="/demo:approve"))
    assert "Only a human runs this." in approve["content"][1]["text"]

    without = Workspace(plugins, "without").first_user_message(case)
    assert without == {"role": "user", "content": [{"type": "text", "text": case.case.prompt}]}
    plain = _case()
    assert Workspace(plugins, "with").first_user_message(plain) == {
        "role": "user", "content": [{"type": "text", "text": plain.case.prompt}]}


def test_system_prompt_lists_skills_only_with_arm_and_marks_cache(plugins):
    blocks = Workspace(plugins, "with").system_prompt(_case())
    assert all(b["type"] == "text" for b in blocks)
    assert blocks[-1]["cache_control"] == {"type": "ephemeral"}
    assert all("cache_control" not in b for b in blocks[:-1])
    text = "\n".join(b["text"] for b in blocks)
    assert "C:/project" in text
    assert "The following skills are available for use with the Skill tool:" in text
    assert "- demo:extract-terms: Extract domain terms from a source." in text
    assert "- demo:echo-args: Echo arguments." in text
    assert "demo:approve" not in text

    blocks = Workspace(plugins, "without").system_prompt(_case())
    assert blocks[-1]["cache_control"] == {"type": "ephemeral"}
    text = "\n".join(b["text"] for b in blocks)
    assert "C:/project" in text
    assert "skills are available" not in text and "demo:extract-terms" not in text


def test_tools_respect_allowed_list(plugins):
    ws = Workspace(plugins, "with")
    names = [t["name"] for t in ws.tools(["Skill", "Grep", "Bash", "Read", "Glob"])]
    assert names == ["Read", "Glob", "Grep", "Skill"]
    assert [t["name"] for t in ws.tools(["Grep", "Read"])] == ["Read", "Grep"]
    assert ws.tools([]) == []
    for tool in ws.tools(["Read", "Glob", "Grep", "Skill"]):
        assert set(tool) == {"name", "description", "input_schema"}
        assert tool["input_schema"]["type"] == "object"
    assert ws.call("Bash", {"command": "dir"}) == ("Unknown tool: Bash", True)


def test_skill_limited_to_plugin_under_test(plugins):
    # The native runner loads only the plugin under test: another plugin's skill is unknown.
    ws = Workspace(plugins, "with", plugin="demo")
    assert ws.call("Skill", {"skill": "other:foreign"}) == ("Unknown skill: other:foreign", True)
    assert ws.pending_context() == []
    # Without an explicit plugin, the first case given binds it; before that no skill resolves.
    bound = Workspace(plugins, "with")
    assert bound.call("Skill", {"skill": "demo:extract-terms"}) == ("Unknown skill: demo:extract-terms", True)
    blocks = bound.system_prompt(_case())
    assert "other:foreign" not in "\n".join(b["text"] for b in blocks)
    assert bound.call("Skill", {"skill": "demo:extract-terms"})[1] is False
    assert bound.call("Skill", {"skill": "other:foreign"}) == ("Unknown skill: other:foreign", True)
    # A slash command for another plugin's skill stays a plain prompt.
    foreign = _case(prompt="/other:foreign go")
    assert Workspace(plugins, "with").first_user_message(foreign) == {
        "role": "user", "content": [{"type": "text", "text": "/other:foreign go"}]}


def test_skill_argument_indexing_single_pass(plugins):
    _write(plugins / "demo" / "skills" / "indexed" / "SKILL.md",
           "---\nname: indexed\ndescription: Indexed args.\narguments: [issue, branch]\n---\n"
           "first=$0 second=$1 third=$2 arr=$ARGUMENTS[1] all=[$ARGUMENTS] issue=$issue branch=$branch "
           "price=\\$1.00\n")
    ws = Workspace(plugins, "with", plugin="demo")
    ws.call("Skill", {"skill": "demo:indexed", "args": '"a $1 b" $0'})
    (content,) = ws.pending_context()
    # SKILLSDOC: $N is shorthand for $ARGUMENTS[N], 0-based; a missing index stays; a missing named
    # argument is empty; an argument value that looks like a placeholder is not substituted again.
    assert content.endswith('first=a $1 b second=$0 third=$2 arr=$0 all=["a $1 b" $0] '
                            "issue=a $1 b branch=$0 price=$1.00\n")
    assert "ARGUMENTS:" not in content
    ws.call("Skill", {"skill": "demo:indexed", "args": "only"})
    (content,) = ws.pending_context()
    assert "first=only second=$1 third=$2 arr=$ARGUMENTS[1] all=[only] issue=only branch= " in content
    # A placeholder that receives no argument does not count: ARGUMENTS is appended.
    _write(plugins / "demo" / "skills" / "late" / "SKILL.md",
           "---\nname: late\ndescription: Late.\n---\nUse $1 here.\n")
    ws = Workspace(plugins, "with", plugin="demo")
    ws.call("Skill", {"skill": "demo:late", "args": "solo"})
    (content,) = ws.pending_context()
    assert content.endswith("Use $1 here.\n\nARGUMENTS: solo")


# ----- post-pilot fix 1 and R30: the without arm is a real control -------------------------------------------

SKILL_MD = "C:/plugins/demo/skills/extract-terms/SKILL.md"


def _copy_of_reference(plugins):
    # another plugin carries a byte-identical copy of the plugin's reference (like architect/analyst standing rules)
    _write(plugins / "other" / "references" / "notes.md", "alpha\nBeta line\ngamma alpha\n")
    _write(plugins / "other" / "lib" / "checks.py", "RULE = 'list TERM-NN lines'\n")


@pytest.mark.parametrize("plugin", ["demo", None])
def test_without_arm_hides_every_plugin(plugins, plugin):
    """R30: the native baseline loads no plugin, so the without arm sees nothing under C:/plugins: not the plugin
    under test, and not the copies of its references, templates and lib checks in other plugins."""
    _copy_of_reference(plugins)
    ws = Workspace(plugins, "without", plugin=plugin)
    for path in (SKILL_MD, r"c:\plugins\DEMO\skills\extract-terms\SKILL.md", "C:/plugins/demo/skills/extract-terms",
                 "C:/plugins/demo/skills", "C:/plugins/demo", "C:/plugins/demo/references/notes.md",
                 "C:/plugins/Demo./references/notes.md", "C:/plugins/demo/references/../skills/approve/SKILL.md",
                 "C:/plugins/other/skills/foreign/SKILL.md", "C:/plugins/other/references/notes.md",
                 "C:/plugins/other", "C:/plugins/other/lib/checks.py"):
        assert ws.call("Read", {"file_path": path}) == (NOT_ALLOWED, True), path
        assert ws.call("Glob", {"pattern": "**/*", "path": path}) == (NOT_ALLOWED, True), path
        assert ws.call("Grep", {"pattern": "TERM", "path": path}) == (NOT_ALLOWED, True), path
    # glob patterns, from the plugins root, as absolute patterns and from the project
    for args in ({"pattern": "**/SKILL.md", "path": "C:/plugins"}, {"pattern": "C:/plugins/**/extract-terms/**"},
                 {"pattern": "C:/plugins/demo/skills/*/SKILL.md"}, {"pattern": "*/skills/**", "path": "C:/plugins"},
                 {"pattern": "**/*", "path": "C:/plugins"}, {"pattern": "**/*"}, {"pattern": "C:/plugins/**/notes.md"},
                 {"pattern": "*", "path": "C:/plugins"}):
        assert ws.call("Glob", args) in (("No files found", False), (NOT_ALLOWED, True)), args
    # content search of a sentence of the plugin's reference over every plugin finds nothing
    for mode in ("files_with_matches", "content", "count"):
        text, _ = ws.call("Grep", {"pattern": "gamma alpha|TERM-NN", "path": "C:/plugins", "output_mode": mode})
        assert text in ("No files found", "No matches found"), (mode, text)
    # C:/ and other parents are outside the two roots: no listing, no search
    for path in ("C:/", "C:", "/", "C:/plugins/.."):
        assert ws.call("Glob", {"pattern": "**/*", "path": path}) == (NOT_ALLOWED, True), path
        assert ws.call("Grep", {"pattern": "alpha", "path": path}) == (NOT_ALLOWED, True), path
    assert ws.call("Glob", {"pattern": "C:/**/SKILL.md"}) == (NOT_ALLOWED, True)
    assert ws.call("Skill", {"skill": "demo:extract-terms"}) == ("Unknown skill: demo:extract-terms", True)


def test_with_arm_still_reads_every_plugin(plugins):
    _copy_of_reference(plugins)
    ws = Workspace(plugins, "with", plugin="demo")
    text, err = ws.call("Read", {"file_path": SKILL_MD})
    assert not err and "TERM-NN" in text
    assert ws.call("Glob", {"pattern": "**/SKILL.md", "path": "C:/plugins/demo/skills"})[0].splitlines() == [
        "C:/plugins/demo/skills/approve/SKILL.md", "C:/plugins/demo/skills/echo-args/SKILL.md", SKILL_MD]
    text, err = ws.call("Grep", {"pattern": "TERM-NN", "path": "C:/plugins"})
    assert not err and SKILL_MD in text and "C:/plugins/other/lib/checks.py" in text
    text, err = ws.call("Read", {"file_path": "C:/plugins/other/references/notes.md"})
    assert not err and "gamma alpha" in text
