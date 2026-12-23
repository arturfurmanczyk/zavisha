from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

import pytest

from zavisha_core.approval_click import (
    CLICKS_FILE,
    ApprovalCall,
    Click,
    ClickError,
    check,
    latest_click,
    parse_command,
)

SCRIPT = "C:/Users/me/.claude/plugins/zavisha/scripts/approve.py"
QUESTION = "Approve knowledge/product.md?"


def cmd(root: Path | None = None, rel: str = "knowledge/product.md", by: str = "Ann", extra: str = "", file: str | None = None) -> str:
    """The approval command; <file> is absolute under root unless given verbatim."""
    if file is None:
        file = str(root / rel) if root is not None else rel
    return f'uv run --script "{SCRIPT}" "{file}" --by "{by}"{extra}'


def ask(tool_id: str, question: str = QUESTION, labels: tuple[str, ...] = ("Approve knowledge/product.md",)) -> dict:
    options = [{"label": label, "description": "d"} for label in labels]
    return {
        "type": "assistant",
        "uuid": f"a-{tool_id}",
        "message": {"role": "assistant", "content": [{
            "type": "tool_use", "id": tool_id, "name": "AskUserQuestion",
            "input": {"questions": [{"question": question, "header": "H", "multiSelect": False, "options": options}]},
        }]},
    }


def answer(tool_id: str, label: str, question: str = QUESTION) -> dict:
    return {
        "type": "user",
        "message": {"role": "user", "content": [{
            "type": "tool_result", "tool_use_id": tool_id,
            "content": f'Your questions have been answered: "{question}"="{label}".',
        }]},
        "toolUseResult": {"questions": [{"question": question}], "answers": {question: label}},
        "sourceToolAssistantUUID": f"a-{tool_id}",
    }


def other_tool(tool_id: str, name: str = "TodoWrite") -> list[dict]:
    return [
        {"type": "assistant", "message": {"role": "assistant", "content": [
            {"type": "tool_use", "id": tool_id, "name": name, "input": {"todos": []}}]}},
        {"type": "user", "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": tool_id, "content": "ok"}]},
         "toolUseResult": {"oldTodos": [], "newTodos": []}},
    ]


def typed(text: str = "wait") -> dict:
    return {"type": "user", "message": {"role": "user", "content": text}}


def typed_list(text: str = "wait") -> dict:
    return {"type": "user", "message": {"role": "user", "content": [{"type": "text", "text": text}]}}


def meta(text: str = "hook output") -> dict:
    return {"type": "user", "isMeta": True, "message": {"role": "user", "content": [{"type": "text", "text": text}]}}


def noise() -> dict:
    return {"type": "data-flow-records", "records": []}


def write_transcript(tmp_path: Path, records: list[dict], tail: str = "") -> Path:
    path = tmp_path / "session" / "t.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records) + tail
    path.write_bytes(text.encode("utf-8"))
    return path


def project(tmp_path: Path) -> Path:
    root = tmp_path / "proj"
    (root / "knowledge").mkdir(parents=True, exist_ok=True)
    for name in ("product.md", "domain.md"):
        (root / "knowledge" / name).write_text("x\n", encoding="utf-8")
    return root


def clicked(tmp_path: Path, label: str = "Approve knowledge/product.md", after: list[dict] | None = None) -> Path:
    """A click on `label`, offered as an option of the question."""
    return write_transcript(tmp_path, [typed("approve please"), ask("toolu_1", labels=(label, "Stop")),
                                       answer("toolu_1", label), *(after or [])])


def used_lines(root: Path) -> list[dict]:
    path = root / CLICKS_FILE
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


# --- check(): allowed cases -------------------------------------------------


def test_matching_click_allows_and_records_once(tmp_path):
    root = project(tmp_path)
    d = check(cmd(root), str(clicked(tmp_path)), root)
    assert d.allow and not d.block
    lines = used_lines(root)
    assert len(lines) == 1
    assert lines[0]["tool_use_id"] == "toolu_1"
    assert lines[0]["file"] == "knowledge/product.md"
    assert lines[0]["time"]


def test_polish_label_allows(tmp_path):
    root = project(tmp_path)
    t = clicked(tmp_path, "Zatwierdź knowledge/product.md")
    assert check(cmd(root), str(t), root).allow


def test_absolute_file_resolving_to_clicked_path_allows(tmp_path):
    root = project(tmp_path)
    absolute = str(root / "knowledge" / ".." / "knowledge" / "product.md")
    assert check(cmd(file=absolute), str(clicked(tmp_path)), root).allow


def test_forward_slash_absolute_file_allows(tmp_path):
    root = project(tmp_path)
    absolute = str(root / "knowledge" / "product.md").replace("\\", "/")
    assert check(cmd(file=absolute), str(clicked(tmp_path)), root).allow


@pytest.mark.parametrize("rel", ["knowledge/product.md", "knowledge\\product.md", "./knowledge/product.md"])
def test_relative_file_blocks_with_absolute_path_hint(tmp_path, rel):
    root = project(tmp_path)
    d = check(cmd(file=rel), str(clicked(tmp_path)), root)
    assert d.block and not d.allow
    assert "absolute path" in d.reason
    assert used_lines(root) == []


def test_other_tool_results_after_click_do_not_matter(tmp_path):
    root = project(tmp_path)
    t = clicked(tmp_path, after=[*other_tool("toolu_2"), meta(), noise(), *other_tool("toolu_3", "TaskUpdate")])
    assert check(cmd(root), str(t), root).allow


def test_free_text_equal_to_approve_label_does_not_count(tmp_path):
    # Text typed in the question's "Other" field never approves, even when it reads like the label.
    root = project(tmp_path)
    t = write_transcript(tmp_path, [ask("toolu_1", labels=("Skip knowledge/product.md",)),
                                    answer("toolu_1", "Approve knowledge/product.md")])
    d = check(cmd(root), str(t), root)
    assert d.block and not d.allow
    assert used_lines(root) == []


def test_other_attachment_after_click_does_not_matter(tmp_path):
    root = project(tmp_path)
    t = clicked(tmp_path, after=[{"type": "attachment", "attachment": {"type": "hook_success", "content": "ok"}}])
    assert check(cmd(root), str(t), root).allow


@pytest.mark.parametrize("name", ["Read", "Grep", "Bash"])
def test_non_editing_tool_after_click_does_not_matter(tmp_path, name):
    root = project(tmp_path)
    assert check(cmd(root), str(clicked(tmp_path, after=other_tool("toolu_2", name))), root).allow


# --- the Zavisha project below the folder Claude Code was opened in ----------


def nested_project(tmp_path: Path, config: bool) -> tuple[Path, Path]:
    """(the folder Claude Code was opened in, the Zavisha project inside it)."""
    outer = tmp_path / "work"
    inner = outer / "client" / "proj"
    for name in ("product.md", "domain.md"):
        p = inner / "knowledge" / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x\n", encoding="utf-8")
    if config:
        (inner / ".zavisha").mkdir()
        (inner / ".zavisha" / "config.yml").write_text("x: 1\n", encoding="utf-8")
    return outer, inner


@pytest.mark.parametrize("config", [True, False])
def test_label_relative_to_zavisha_root_below_hook_root_allows(tmp_path, config):
    outer, inner = nested_project(tmp_path, config)
    d = check(cmd(inner), str(clicked(tmp_path)), outer)
    assert d.allow and not d.block
    assert len(used_lines(inner)) == 1
    assert not (outer / CLICKS_FILE).exists()


def test_label_relative_to_hook_root_still_allows_in_nested_layout(tmp_path):
    outer, inner = nested_project(tmp_path, True)
    t = clicked(tmp_path, "Approve client/proj/knowledge/product.md")
    assert check(cmd(inner), str(t), outer).allow
    assert len(used_lines(inner)) == 1


def test_nested_layout_click_for_other_file_blocks(tmp_path):
    outer, inner = nested_project(tmp_path, True)
    t = clicked(tmp_path, "Approve knowledge/domain.md")
    assert check(cmd(inner), str(t), outer).block
    assert used_lines(inner) == [] and used_lines(outer) == []


def test_file_outside_any_zavisha_project_records_under_hook_root(tmp_path):
    root = tmp_path / "plain"
    (root / "docs").mkdir(parents=True)
    (root / "docs" / "a.md").write_text("x\n", encoding="utf-8")
    t = write_transcript(tmp_path, [ask("toolu_1", labels=("Approve docs/a.md",)), answer("toolu_1", "Approve docs/a.md")])
    assert check(cmd(root, "docs/a.md"), str(t), root).allow
    assert len(used_lines(root)) == 1


# --- check(): blocked cases --------------------------------------------------


def test_click_for_another_file_blocks_and_records_nothing(tmp_path):
    root = project(tmp_path)
    t = clicked(tmp_path, "Approve knowledge/domain.md")
    d = check(cmd(root), str(t), root)
    assert d.block and not d.allow
    assert used_lines(root) == []


def test_same_click_twice_blocks_second(tmp_path):
    root = project(tmp_path)
    t = str(clicked(tmp_path))
    assert check(cmd(root), t, root).allow
    second = check(cmd(root), t, root)
    assert second.block and not second.allow
    assert "used" in second.reason
    assert len(used_lines(root)) == 1


def test_same_click_in_parallel_calls_allows_only_one(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    root = project(tmp_path)
    t = str(clicked(tmp_path))
    with ThreadPoolExecutor(max_workers=8) as pool:
        decisions = list(pool.map(lambda _: check(cmd(root), t, root), range(8)))
    assert sum(d.allow for d in decisions) == 1
    assert len(used_lines(root)) == 1


@pytest.mark.parametrize("message", [typed(), typed_list()])
def test_typed_message_after_click_blocks(tmp_path, message):
    root = project(tmp_path)
    t = clicked(tmp_path, after=[message])
    assert check(cmd(root), str(t), root).block


def queued(text: str = "wait, do not approve") -> dict:
    """A message the user typed while the agent was working (written as an attachment)."""
    return {"type": "attachment", "attachment": {"type": "queued_command", "prompt": text, "commandMode": "prompt"}}


def test_queued_message_after_click_blocks(tmp_path):
    root = project(tmp_path)
    t = clicked(tmp_path, after=[*other_tool("toolu_2"), queued()])
    assert latest_click(t) is None
    d = check(cmd(root), str(t), root)
    assert d.block and not d.allow
    assert used_lines(root) == []


@pytest.mark.parametrize("item", [
    {"type": "text", "text": "no, stop"},
    {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "AAAA"}},
])
def test_rejected_tool_call_with_user_message_after_click_blocks(tmp_path, item):
    root = project(tmp_path)
    rejected = {"type": "user", "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "toolu_2", "is_error": True, "content": "The user doesn't want to proceed"},
        item]}}
    t = clicked(tmp_path, after=[other_tool("toolu_2")[0], rejected])
    assert latest_click(t) is None
    assert check(cmd(root), str(t), root).block


@pytest.mark.parametrize("name", ["Write", "Edit", "MultiEdit", "NotebookEdit"])
def test_file_edit_after_click_blocks(tmp_path, name):
    # The agent may not change any file between the user's click and the approval.
    root = project(tmp_path)
    t = clicked(tmp_path, after=other_tool("toolu_2", name))
    assert latest_click(t) is None
    d = check(cmd(root), str(t), root)
    assert d.block and not d.allow
    assert used_lines(root) == []


def test_file_edit_in_same_message_after_question_blocks(tmp_path):
    root = project(tmp_path)
    q = ask("toolu_1")
    q["message"]["content"].append({"type": "tool_use", "id": "toolu_w", "name": "Write",
                                    "input": {"file_path": "x", "content": "y"}})
    t = write_transcript(tmp_path, [typed("go"), q, answer("toolu_1", "Approve knowledge/product.md")])
    assert check(cmd(root), str(t), root).block


def test_file_edit_before_click_does_not_matter(tmp_path):
    root = project(tmp_path)
    t = write_transcript(tmp_path, [typed("go"), *other_tool("toolu_0", "Edit"), ask("toolu_1"),
                                    answer("toolu_1", "Approve knowledge/product.md")])
    assert check(cmd(root), str(t), root).allow


def test_newer_question_answered_skip_blocks(tmp_path):
    root = project(tmp_path)
    t = clicked(tmp_path, after=[ask("toolu_9", "Next?", ("Skip knowledge/product.md",)),
                                 answer("toolu_9", "Skip knowledge/product.md", "Next?")])
    assert check(cmd(root), str(t), root).block


def test_newer_question_rejected_blocks(tmp_path):
    root = project(tmp_path)
    rejected = {"type": "user", "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "toolu_9", "is_error": True, "content": "The user doesn't want to proceed"}]},
        "toolUseResult": "Error: rejected"}
    t = clicked(tmp_path, after=[ask("toolu_9", "Next?"), rejected])
    assert check(cmd(root), str(t), root).block


@pytest.mark.parametrize("label", ["Skip knowledge/product.md", "yes, approve it", "Approve", "Approve  knowledge/product.md"])
def test_skip_or_free_text_blocks(tmp_path, label):
    root = project(tmp_path)
    assert check(cmd(root), str(clicked(tmp_path, label)), root).block


def test_no_click_at_all_blocks(tmp_path):
    root = project(tmp_path)
    t = write_transcript(tmp_path, [typed("approve it"), *other_tool("toolu_2")])
    assert check(cmd(root), str(t), root).block


def test_question_result_without_its_tool_use_is_not_a_click(tmp_path):
    root = project(tmp_path)
    t = write_transcript(tmp_path, [typed("go"), answer("toolu_1", "Approve knowledge/product.md")])
    assert check(cmd(root), str(t), root).block


def test_answers_shape_from_another_tool_is_not_a_click(tmp_path):
    root = project(tmp_path)
    records = other_tool("toolu_5", "mcp__x__ask")
    records[1]["toolUseResult"] = {"questions": [], "answers": {"q": "Approve knowledge/product.md"}}
    t = write_transcript(tmp_path, [typed("go"), *records])
    assert check(cmd(root), str(t), root).block


def assert_unchecked(d) -> None:
    assert d.block and not d.allow
    assert "could not be checked" in d.reason
    assert "uv run --script" in d.reason


def test_missing_transcript_path_blocks_with_fallback(tmp_path):
    root = project(tmp_path)
    assert_unchecked(check(cmd(root), None, root))
    assert_unchecked(check(cmd(root), "", root))


def test_missing_transcript_file_blocks_with_fallback(tmp_path):
    root = project(tmp_path)
    assert_unchecked(check(cmd(root), str(tmp_path / "nope.jsonl"), root))


def test_corrupt_line_in_scanned_part_blocks_with_fallback(tmp_path):
    root = project(tmp_path)
    path = clicked(tmp_path)
    path.write_bytes(path.read_bytes() + b"{not json\n")
    assert_unchecked(check(cmd(root), str(path), root))
    assert used_lines(root) == []


def test_corrupt_line_before_scanned_part_is_ignored(tmp_path):
    root = project(tmp_path)
    path = tmp_path / "t.jsonl"
    path.write_bytes(b"{not json\n" + clicked(tmp_path).read_bytes())
    assert check(cmd(root), str(path), root).allow


def test_user_record_without_message_blocks_with_fallback(tmp_path):
    root = project(tmp_path)
    t = clicked(tmp_path, after=[{"type": "user", "content": "odd"}])
    assert_unchecked(check(cmd(root), str(t), root))


def test_corrupt_used_clicks_file_blocks(tmp_path):
    root = project(tmp_path)
    (root / CLICKS_FILE).parent.mkdir(parents=True)
    (root / CLICKS_FILE).write_text("garbage\n", encoding="utf-8")
    assert check(cmd(root), str(clicked(tmp_path)), root).block


@pytest.mark.parametrize("extra", [
    " ; rm x", " && echo hi", " || echo hi", " | tee x", " & echo hi", " > out.txt", " < in.txt",
    " `whoami`", ' --note "$(whoami)"', "\necho hi", "\r\necho hi",
    f' ; uv run --script "{SCRIPT}" "knowledge/domain.md" --by "Ann"',
])
def test_chained_or_redirected_command_blocks(tmp_path, extra):
    root = project(tmp_path)
    d = check(cmd(root, extra=extra), str(clicked(tmp_path)), root)
    assert d.block and not d.allow
    assert used_lines(root) == []


def test_shape_block_says_click_unused_and_gives_shape(tmp_path):
    root = project(tmp_path)
    d = check(cmd(root, extra=" && echo hi"), str(clicked(tmp_path)), root)
    assert d.block
    assert "not used" in d.reason
    assert 'uv run --script "<plugin root>/scripts/approve.py" "<absolute file path>" --by "<name>"' in d.reason
    assert d.reason.lower().index("retry") < d.reason.index("Run button")


def test_second_marker_blocks(tmp_path):
    root = project(tmp_path)
    c = cmd(root, extra=' --note "see approve.py"')
    assert check(c, str(clicked(tmp_path)), root).block


# PowerShell evaluates a bare word starting with '(' or '$' as an expression.
POWERSHELL_PROBES = [
    ' --note ([IO.File]::Delete([char]120))',
    ' --note $ExecutionContext.InvokeCommand.InvokeScript([char]120)',
]


@pytest.mark.parametrize("extra", POWERSHELL_PROBES)
def test_powershell_expression_in_note_blocks(tmp_path, extra):
    root = project(tmp_path)
    d = check(cmd(root, extra=extra), str(clicked(tmp_path)), root)
    assert d.block and not d.allow
    assert used_lines(root) == []


def test_powershell_expression_in_by_blocks(tmp_path):
    root = project(tmp_path)
    c = f'uv run --script "{SCRIPT}" "{root / "knowledge" / "product.md"}" --by $ExecutionContext.InvokeCommand.InvokeScript([char]120)'
    assert parse_command(c) is None
    assert check(c, str(clicked(tmp_path)), root).block


# PowerShell ends a string at any typographic quote (U+2018-U+201F), so the
# parenthesised part would run as code.
CURLY_PROBE = "x” (Write-Output INJECTED) “y"


@pytest.mark.parametrize("position", ["script", "file", "by", "note"])
@pytest.mark.parametrize("quote", ["‘", "’", "‚", "‛", "“", "”", "„", "‟"])
def test_typographic_quote_in_any_value_blocks(tmp_path, position, quote):
    root = project(tmp_path)
    probe = CURLY_PROBE.replace("”", quote)
    values = {"script": SCRIPT, "file": str(root / "knowledge" / "product.md"), "by": "Ann", "note": "ok"}
    values[position] = probe if position != "script" else probe + "/scripts/approve.py"
    c = f'uv run --script "{values["script"]}" "{values["file"]}" --by "{values["by"]}" --note "{values["note"]}"'
    assert parse_command(c) is None
    assert check(c, str(clicked(tmp_path)), root).block
    assert used_lines(root) == []


@pytest.mark.parametrize("char", ["\t", "\x00", "\x1b", "\x7f", "\x85"])
def test_control_character_blocks(tmp_path, char):
    root = project(tmp_path)
    assert parse_command(cmd(root, by=f"A{char}nn")) is None


def test_non_ascii_name_allowed(tmp_path):
    root = project(tmp_path)
    c = cmd(root, by="Artur Furmańczyk", extra=' --note "zgoda, żółć"')
    assert parse_command(c).by == "Artur Furmańczyk"
    assert check(c, str(clicked(tmp_path)), root).allow


# --- parse_command -----------------------------------------------------------


def test_parse_bash_style():
    assert parse_command(cmd()) == ApprovalCall("knowledge/product.md", "Ann", None)
    assert parse_command(cmd(extra=' --note "looks good"')) == ApprovalCall("knowledge/product.md", "Ann", "looks good")


def test_parse_powershell_style_windows_path():
    c = r'uv run --script "C:\Users\me\.claude\plugins\zavisha\scripts\approve.py" "C:\Users\me\proj\knowledge\product.md" --by "Jan Kowalski"'
    assert parse_command(c) == ApprovalCall(r"C:\Users\me\proj\knowledge\product.md", "Jan Kowalski", None)


Q = '"/p/scripts/approve.py"'


@pytest.mark.parametrize("c", [
    'uv run --script "/p/approve.py" "k.md" --by "Ann"',  # not under scripts/
    f'uv run --script {Q} "k.md"',  # no --by
    f'uv run --script {Q} "k.md" --by',
    f'uv run --script {Q} "k.md" --by ""',
    f'uv run --script {Q} "k.md" --by "Ann" --force',
    f'uv run --script {Q} "k.md" --by "Ann" --note',
    f'python {Q} "k.md" --by "Ann"',
    f'uv run --script {Q} "k.md --by "Ann"',  # unbalanced or glued quotes
    f'uv run --script {Q} "a.md" "b.md" --by "Ann"',
    # every value must be double-quoted
    'uv run --script /p/scripts/approve.py "k.md" --by "Ann"',
    f'uv run --script {Q} k.md --by "Ann"',
    f'uv run --script {Q} "k.md" --by Ann',
    f'uv run --script {Q} "k.md" --by "Ann" --note ok',
    f"uv run --script {Q} 'k.md' --by \"Ann\"",
    f"uv run --script {Q} \"k.md\" --by 'Ann'",
    # '$' expands inside double quotes in both shells
    f'uv run --script {Q} "$HOME/k.md" --by "Ann"',
    f'uv run --script {Q} "k.md" --by "$env:USERNAME"',
    f'uv run --script {Q} "k.md" --by "Ann" --note "${{x}}"',
    'uv run --script "$P/scripts/approve.py" "k.md" --by "Ann"',
    # Bash reads \" as a literal quote, so the words would differ from ours
    f'uv run --script {Q} "C:\\k\\" --by "Ann"',
])
def test_parse_rejects_wrong_shape(c):
    assert parse_command(c) is None


# --- latest_click ------------------------------------------------------------


def test_latest_click_returns_newest_answer(tmp_path):
    t = write_transcript(tmp_path, [
        ask("toolu_1"), answer("toolu_1", "Approve knowledge/product.md"),
        ask("toolu_2", "Q2", ("Approve knowledge/domain.md",)), answer("toolu_2", "Approve knowledge/domain.md", "Q2"),
        *other_tool("toolu_3"),
    ])
    assert latest_click(t) == Click("toolu_2", ["Approve knowledge/domain.md"])


def test_latest_click_none_after_typed_message(tmp_path):
    t = clicked(tmp_path, after=[typed()])
    assert latest_click(t) is None


def test_latest_click_raises_on_unreadable(tmp_path):
    with pytest.raises(ClickError):
        latest_click(tmp_path / "missing.jsonl")
    bad = tmp_path / "bad.jsonl"
    bad.write_bytes(b"\xff\xfe\n")
    with pytest.raises(ClickError):
        latest_click(bad)


# --- background-task notifications after the click ---------------------------

NOTICE = "<task-notification>\n<task-id>b1</task-id>\n<status>completed</status>\n</task-notification>"
ORIGIN = {"kind": "task-notification", "producer": "session-task"}
ASKED = "2026-12-23T08:00:00.000Z"
BEFORE, AFTER = (datetime(2026, 12, 23, h, tzinfo=timezone.utc).timestamp() for h in (7, 9))


def notice_queued(**changes) -> dict:
    """A notification delivered while the agent works, as Claude Code 2.1.308-2.1.354 records it."""
    return {"type": "attachment", "attachment": {"type": "queued_command", "prompt": NOTICE,
                                                 "commandMode": "task-notification", "origin": ORIGIN, **changes}}


def notice_turn(content: object = NOTICE, **changes) -> dict:
    """A notification that starts a new turn, recorded as a user message."""
    return {"type": "user", "message": {"role": "user", "content": content}, "origin": ORIGIN,
            "promptSource": "system", **changes}


def clicked_then(tmp_path: Path, *after: dict, asked: str | None = ASKED, label="Approve knowledge/product.md") -> Path:
    question = ask("toolu_1", labels=(label, "Stop"))
    if asked is not None:
        question["timestamp"] = asked
    return write_transcript(tmp_path, [typed("go"), question, answer("toolu_1", label), *after])


def aged_project(tmp_path: Path, mtime: float = BEFORE) -> Path:
    root = project(tmp_path)
    os.utime(root / "knowledge" / "product.md", (mtime, mtime))
    return root


@pytest.mark.parametrize("notice", [notice_queued(), notice_turn()])
def test_notification_after_click_keeps_the_approval(tmp_path, notice):
    root = aged_project(tmp_path)
    t = str(clicked_then(tmp_path, notice))
    assert check(cmd(root), t, root).allow
    assert check(cmd(root), t, root).block  # still one click, one command


@pytest.mark.parametrize("notice", [notice_queued(), notice_turn()])
def test_notification_blocks_when_the_file_changed_after_the_question(tmp_path, notice):
    root = aged_project(tmp_path, AFTER)
    d = check(cmd(root), str(clicked_then(tmp_path, notice)), root)
    assert d.block and "changed" in d.reason
    assert used_lines(root) == []


def test_notification_blocks_when_another_file_of_the_change_folder_changed(tmp_path):
    root = project(tmp_path)
    (root / ".zavisha").mkdir()
    (root / ".zavisha" / "config.yml").write_text("language: en\n", encoding="utf-8")
    change = root / "openspec" / "changes" / "x"
    (change / "specs").mkdir(parents=True)
    for name, mtime in (("proposal.md", BEFORE), ("specs/spec.md", AFTER)):
        (change / name).write_text("x\n", encoding="utf-8")
        os.utime(change / name, (mtime, mtime))
    rel = "openspec/changes/x/proposal.md"
    t = str(clicked_then(tmp_path, notice_queued(), label=f"Approve {rel}"))
    assert check(cmd(root, rel), t, root).block
    for path in (change / "specs" / "spec.md", change / "specs", change):
        os.utime(path, (BEFORE, BEFORE))
    (change / "specs" / "spec.md").unlink()  # a removed file shows in the time of its folder
    assert check(cmd(root, rel), t, root).block
    os.utime(change / "specs", (BEFORE, BEFORE))
    assert check(cmd(root, rel), t, root).allow


@pytest.mark.parametrize("asked", [None, "yesterday", "2026-12-23T08:00:00"])
def test_notification_blocks_when_the_time_of_the_question_is_unknown(tmp_path, asked):
    root = aged_project(tmp_path)
    assert check(cmd(root), str(clicked_then(tmp_path, notice_queued(), asked=asked)), root).block


@pytest.mark.parametrize("record", [
    notice_queued(commandMode="prompt"),
    notice_queued(origin={"kind": "human"}),
    notice_queued(origin=None),
    notice_queued(prompt="stop"),
    notice_queued(prompt=NOTICE + "\nstop, do not approve"),
    notice_turn(NOTICE + "\nstop, do not approve"),
    notice_queued(prompt=[{"type": "text", "text": NOTICE}]),
    notice_turn(origin={"kind": "human"}),
    notice_turn(origin=None),
    notice_turn(promptSource="typed"),
    notice_turn("stop"),
    notice_turn([{"type": "text", "text": NOTICE}]),
    typed(NOTICE),
    queued(NOTICE),
])
def test_message_not_fully_marked_as_a_notification_still_blocks(tmp_path, record):
    root = aged_project(tmp_path)
    assert check(cmd(root), str(clicked_then(tmp_path, record)), root).block


@pytest.mark.parametrize("cancel", [typed(), queued(), other_tool("toolu_2", "Edit")[0]])
def test_notification_does_not_hide_a_message_or_edit(tmp_path, cancel):
    root = aged_project(tmp_path)
    for i, after in enumerate(((cancel, notice_queued()), (notice_queued(), cancel))):
        assert check(cmd(root), str(clicked_then(tmp_path / str(i), *after)), root).block


def test_a_notification_cancels_by_default_for_other_callers(tmp_path):
    t = clicked_then(tmp_path, notice_queued())
    assert latest_click(t) is None
    assert latest_click(t, skip_notifications=True).notified


def handback() -> dict:
    """The report of a finished subagent, recorded as a meta user message."""
    return {**meta("report"), "promptSource": "system", "origin": {"kind": "peer", "handback": True}}


def test_subagent_report_after_click_needs_unchanged_files(tmp_path):
    t = str(clicked_then(tmp_path, handback()))
    root = aged_project(tmp_path, AFTER)
    assert check(cmd(root), t, root).block
    aged_project(tmp_path)
    assert check(cmd(root), t, root).allow


def test_file_in_the_project_root_is_judged_alone(tmp_path):
    root = project(tmp_path)
    (root / ".zavisha").mkdir()
    (root / ".zavisha" / "config.yml").write_text("language: en\n", encoding="utf-8")
    (root / "SPEC.md").write_text("x\n", encoding="utf-8")
    os.utime(root / "SPEC.md", (BEFORE, BEFORE))
    t = str(clicked_then(tmp_path, notice_queued(), label="Approve SPEC.md"))
    assert check(cmd(root, "SPEC.md"), t, root).allow
