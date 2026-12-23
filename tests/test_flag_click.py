from __future__ import annotations

import os
from datetime import datetime, timezone

import pytest

from zavisha_core import flag_click
from test_approval_click import answer, notice_queued, notice_turn, other_tool, project, typed, write_transcript

S = "C:/Users/me/.claude/plugins/zavisha/scripts/flags.py"
LABELS = {"not-applicable": ("Not applicable", "Nie dotyczy"), "addressed": ("Requirement added", "Wymóg dopisany"),
          "handed-over": ("To an expert", "Do eksperta"), "accepted": ("Accept the risk", "Przyjmuję ryzyko")}


def decide(flag="FLAG-003", status="accepted", by="product owner", reason="low volume", evidence=""):
    tail = f' --evidence "{evidence}"' if evidence else ""
    return f'uv run --script "{S}" decide {flag} --status {status} --by "{by}" --reason "{reason}"{tail}'


def unlink(flag="FLAG-003", change="20261222-x", by="product owner", reason="other change"):
    return f'uv run --script "{S}" unlink {flag} --change "{change}" --by "{by}" --reason "{reason}"'


def ask(label, description, tool_id="toolu_1"):
    options = [{"label": label, "description": description}, {"label": "Leave open", "description": "d"}]
    return {"type": "assistant", "message": {"role": "assistant", "content": [{
        "type": "tool_use", "id": tool_id, "name": "AskUserQuestion",
        "input": {"questions": [{"question": "FLAG?", "header": "H", "multiSelect": False, "options": options}]}}]}}


def clicked(tmp_path, label="FLAG-003: Accept the risk", description=None, answered=None, after=()):
    if description is None:
        description = flag_click.option_texts("product owner", "low volume", "")[0]
    return str(write_transcript(tmp_path, [typed("go"), ask(label, description),
                                           answer("toolu_1", answered or label, "FLAG?"), *after]))


def test_option_texts():
    assert flag_click.option_texts("product owner", "low volume", "") == (
        "Reason: low volume / By: product owner / Evidence: -",
        "Powód: low volume / Decyduje: product owner / Dowód: -")


@pytest.mark.parametrize("status", sorted(LABELS))
@pytest.mark.parametrize("lang", [0, 1])
def test_decide_after_the_click(tmp_path, status, lang):
    root = project(tmp_path)
    label = f"FLAG-003: {LABELS[status][lang]}"
    description = flag_click.option_texts("product owner", "low volume", "REQ-001")[lang]
    d = flag_click.check(decide(status=status, evidence="REQ-001"), clicked(tmp_path, label, description), root)
    assert d.allow and not d.block, d.reason


@pytest.mark.parametrize("label,lang", [("FLAG-003: Unlink from 20261222-x", 0),
                                        ("FLAG-003: Odepnij od 20261222-x", 1)])
def test_unlink_after_its_click(tmp_path, label, lang):
    root = project(tmp_path)
    description = flag_click.option_texts("product owner", "other change", "20261222-x")[lang]
    assert flag_click.check(unlink(), clicked(tmp_path, label, description), root).allow


# AC-5
def test_no_click_blocks(tmp_path):
    root = project(tmp_path)
    t = str(write_transcript(tmp_path, [typed("accept it all")]))
    assert flag_click.check(decide(), t, root).block
    assert flag_click.check(decide(), None, root).block


# AC-9 (and another flag or status)
@pytest.mark.parametrize("command", [
    decide(flag="FLAG-004"), decide(status="not-applicable"), decide(reason="low volume."),
    decide(by="owner"), decide(evidence="REQ-001")])
def test_anything_different_blocks(tmp_path, command):
    root = project(tmp_path)
    assert flag_click.check(command, clicked(tmp_path), root).block


def test_click_is_used_once(tmp_path):
    root = project(tmp_path)
    t = clicked(tmp_path)
    assert flag_click.check(decide(), t, root).allow
    assert flag_click.check(decide(), t, root).block


@pytest.mark.parametrize("after", [[typed("wait")], other_tool("toolu_2", "Edit")], ids=["message", "edit"])
def test_message_or_edit_after_the_click_blocks(tmp_path, after):
    root = project(tmp_path)
    assert flag_click.check(decide(), clicked(tmp_path, after=after), root).block


@pytest.mark.parametrize("answered", ["Leave open", "FLAG-003: yes, accept it"])
def test_leave_open_and_typed_answers_block(tmp_path, answered):
    root = project(tmp_path)
    assert flag_click.check(decide(), clicked(tmp_path, answered=answered), root).block


@pytest.mark.parametrize("command", [
    decide() + "; git status", decide() + " && git status", decide() + " | cat",
    f'uv run --script "{S}" list; ' + decide(),
    'python -c "from zavisha_core import flags; flags.decide()"',
    'python -c "import zavisha_core.flags"',
    f'bash -c "uv run {S} decide FLAG-003 --status accepted"'])
def test_compound_and_import_forms_block(tmp_path, command):
    root = project(tmp_path)
    assert flag_click.is_decision(command)
    assert flag_click.check(command, clicked(tmp_path), root).block


# RF-2 and RF-4
@pytest.mark.parametrize("command", [
    f'uv run --script "{S}" add --area law --fact "we decide later" --source "S-1" --found-by "x: y"',
    f'uv run --script "{S}" add --area law --fact "Zgoda | odmowa\ndecide później" --source "S-1" --found-by "x: y"',
    f'uv run --script "{S}" list --unresolved', "python src/flags.py", "git add src/flags.py",
    "python src/feature_flags.py decide"])
def test_other_commands_are_left_alone(command):
    assert not flag_click.is_decision(command)


# RF-2 and RF-4: a quoted value glued to its option is one word; "decide" in it is not the subcommand
@pytest.mark.parametrize("command", [
    f'uv run --script "{S}" looked --for "c" --stage specify --material "m" --result law="we decide later"',
    f'uv run --script "{S}" add --area law --fact="we decide later" --source "S-1" --found-by "x: y"',
    f'uv run --script "{S}" add --area law --fact="unlink | later" --source "S-1" --found-by "x: y"'])
def test_glued_quoted_values_are_left_alone(command):
    assert not flag_click.is_decision(command)


# AC-5: glued quoting around the subcommand still counts
@pytest.mark.parametrize("command", [
    f'uv run --script "{S}""" decide FLAG-003 --status accepted --by="x" --reason "y"',
    f'uv run --script "{S}" "dec"ide FLAG-003 --status accepted',
    f"uv run --script {S}' 'decide FLAG-003 --status accepted"])
def test_glued_decide_is_a_decision(command):
    assert flag_click.is_decision(command)


# RF-2: a simple run of the own script, with uv or interpreter options, may name the register in a value
@pytest.mark.parametrize("command,own", [
    (f'uv run --python 3.12 --script "{S}" looked --material "m" --result "law=ok"', True),
    (f'uv run -p 3.12 --no-project -q "{S}" list', True),
    (f'uv run --python=3.12 --with=pyyaml --script "{S}" list', True),
    (f'python -u -X utf8 "{S}" list', True),
    (f'uv run python -B "{S}" list', True),
    ("uv run --directory flags.py python -c \"open('x','w')\"", False),
    ("uv run --with flags.py python make.py", False),
    (f'uv run --unknown-option "{S}" list', False),
    (f'python -c "print(1)" "{S}"', False),
    (f'python -m flags "{S}"', False)])
def test_runs_own_script(command, own):
    assert flag_click.runs_own_script(command) is own


# AC-5: a double-quoted value that runs code ($( or a backtick) makes the command compound
@pytest.mark.parametrize("command", [
    f'uv run --script "{S}" add --area law --fact "$(echo decide)" --source "S-1" --found-by "x: y"',
    f'uv run --script "{S}" add --area law --fact "`echo unlink`" --source "S-1" --found-by "x: y"'])
def test_code_in_double_quotes_is_a_decision(command):
    assert flag_click.is_decision(command)


# RF-4: single quotes run no code, so $( or a backtick there leaves the command simple
@pytest.mark.parametrize("command", [
    f"uv run --script \"{S}\" add --area law --fact 'we decide $(later)' --source \"S-1\" --found-by \"x: y\"",
    f"uv run --script \"{S}\" add --area law --fact 'we `decide` later' --source \"S-1\" --found-by \"x: y\""])
def test_code_signs_in_single_quotes_are_left_alone(command):
    assert not flag_click.is_decision(command)


def test_chained_decide_is_a_decision():
    assert flag_click.is_decision(f'uv run --script "{S}" list; uv run --script "{S}" decide FLAG-001 --status accepted')


# AC-5: a subcommand the shell works out or unescapes first counts as a decision
@pytest.mark.parametrize("tail", ["$X FLAG-001", "de\\cide FLAG-001", "{decide,FLAG-001}", "$env:X FLAG-001", "@a",
                                  "dec[i]de FLAG-001", "$X$Y FLAG-001 && echo x"])
def test_hidden_subcommand_is_a_decision(tail):
    assert flag_click.is_decision(f"X=y python {S} {tail}")


# RF-4
@pytest.mark.parametrize("command", [
    "git add src/flags.py $F", "cp src/flags.py $DEST", f'uv run --script "{S}" add --area money --fact "$5 fee, decide"',
    f"python {S} list > out.txt"])
def test_shell_signs_elsewhere_are_left_alone(command):
    assert not flag_click.is_decision(command)


# A reason may name another guarded script: the flag check decides, not the approval check
@pytest.mark.parametrize("reason", ["approve.py logs names", "attestation.yml is not touched", "skill_attest.py is not used"])
def test_reason_naming_another_script_is_routed_to_the_flag_check(tmp_path, reason):
    from zavisha_core import guard
    root = project(tmp_path)
    description = flag_click.option_texts("product owner", reason, "")[0]
    data = {"tool_name": "Bash", "cwd": str(root), "tool_input": {"command": decide(reason=reason)},
            "transcript_path": clicked(tmp_path, description=description)}
    assert guard.decide(data, root).allow
    assert guard.decide(data, root).block  # the click is used


# --- background-task notifications after the click ---

ASKED = "2026-12-23T08:00:00.000Z"
BEFORE, AFTER = (datetime(2026, 12, 23, h, tzinfo=timezone.utc).timestamp() for h in (7, 9))


def aged(tmp_path, **mtimes):
    """A project with a register and a requirement; every file is older than the question unless named."""
    root = project(tmp_path)
    files = {"register": root / "knowledge/analysis/flags.md", "requirements": root / "knowledge/analysis/requirements.md",
             "spec": root / "specs/x/spec.md"}
    for name, path in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x\n", encoding="utf-8")
    for path in [*root.rglob("*"), root]:
        os.utime(path, (BEFORE, BEFORE))
    for name, mtime in mtimes.items():
        os.utime(files[name], (mtime, mtime))
    return root


def asked(tmp_path, *after, label="FLAG-003: Accept the risk", evidence=""):
    question = ask(label, flag_click.option_texts("product owner", "low volume", evidence)[0])
    question["timestamp"] = ASKED
    return str(write_transcript(tmp_path, [typed("go"), question, answer("toolu_1", label, "FLAG?"), *after]))


@pytest.mark.parametrize("notice", [notice_queued(), notice_turn()])
def test_background_notification_after_the_click_keeps_the_decision(tmp_path, notice):
    root = aged(tmp_path, requirements=AFTER)  # no evidence is cited, so only the register matters
    t = asked(tmp_path, notice)
    assert flag_click.check(decide(), t, root).allow
    assert flag_click.check(decide(), t, root).block


def test_notification_blocks_when_the_register_changed_after_the_question(tmp_path):
    root = aged(tmp_path, register=AFTER)
    d = flag_click.check(decide(), asked(tmp_path, notice_queued()), root)
    assert d.block and "changed" in d.reason
    assert flag_click.check(decide(), asked(tmp_path), root).allow  # the click was not used; no notification, no check


@pytest.mark.parametrize("changed", ["requirements", "spec"])
def test_notification_blocks_when_the_evidence_may_have_changed(tmp_path, changed):
    command = decide(status="addressed", evidence="REQ-001")
    t = asked(tmp_path, notice_queued(), label="FLAG-003: Requirement added", evidence="REQ-001")
    assert flag_click.check(command, t, aged(tmp_path, **{changed: AFTER})).block
    assert flag_click.check(command, t, aged(tmp_path)).allow


def test_notification_blocks_without_a_register_to_check(tmp_path):
    assert flag_click.check(decide(), asked(tmp_path, notice_queued()), project(tmp_path)).block


@pytest.mark.parametrize("record", [typed(), notice_queued(commandMode="prompt"), notice_turn(origin={"kind": "human"})])
def test_message_beside_a_notification_still_cancels_the_decision(tmp_path, record):
    assert flag_click.check(decide(), asked(tmp_path, record, notice_queued()), aged(tmp_path)).block
