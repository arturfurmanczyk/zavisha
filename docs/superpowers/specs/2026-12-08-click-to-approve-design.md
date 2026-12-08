# Click to approve

Status: proposed, 2026-12-08.

## Why

Since 0.8.0 every Zavisha step moves forward with buttons, except approval. After a gate the user still
gets one long `uv run --script ".../approve.py" "<file>" --by "<name>"` line per file, with a Run button.
For the analysts and other non-technical people Zavisha is meant for, this reads as "run this console
command", and it was the one place left where they had to. The user asked for approval to be buttons as
well, one file per step when there are several.

Approval stays a person's decision. What changes is how the person gives it: by clicking an option the
question tool shows, instead of running a command. The guarantee that an agent cannot approve on its own
must stay, checked by code, not by the agent's good behaviour.

## Goals

- Approval is a click: for each file, the user sees what it holds and what the gate found, then clicks
  "Approve <file>" or "Skip". After the click the agent runs the approval itself.
- Several files: one question per file, in sequence. Skipping one moves to the next.
- The guard lets an approval through only when the user's click for exactly that file is the latest answer
  in the session record. Without such a click it blocks, as today.
- `/zavisha:approve` and the "What next" after a gate offer approval as an option to click, so nothing has
  to be typed.

## Non-goals

- No change to what `approve.py` checks or writes (metadata checks, gate report, log row, feedback
  signals).
- No batch approval: one click never approves more than one file.

## Anti-goals

- The agent approves without the user's click on that file.
- A click is reused: for another file, or a second time.
- A click carries something else along: the guarded command can only be the bare approval.
- The guard fails open: when it cannot read or understand the session record, it blocks.

## Approaches

1. **Chosen: click checked by the guard.** The agent asks with the question tool; the app writes the
   user's answer to the session record (transcript), which the agent cannot write through its tools. The
   guard hook reads the record and lets `approve.py` through only after a matching click.
2. Keep the Run-button line, one file per step, shorter text. No security change, but it still looks like
   a console command, which is the complaint.
3. Agent runs approve after a click with nothing checking it. Simplest, but the guarantee becomes "the agent
   says you clicked". Rejected.

## How a click is recorded (checked on 2026-12-08)

In the transcript (`transcript_path` in the hook input, JSON lines), the answer to an `AskUserQuestion`
call is a record with `type: "user"`, a `tool_result` content item whose `tool_use_id` is the question's
id, and a structured `toolUseResult`:
`{"questions": [...], "answers": {"<question text>": "<chosen label or the user's own text>"}}`.
The question's `tool_use` (with its `options`) is in the preceding assistant record.

## Design

### Approval question (skill side)

- Before each file, the agent shows what step 1–5 of `/zavisha:approve` already show: frontmatter, what
  changed, `ASSUMPTION` claims, and the gate outcome in plain words.
- Then one question, one file, `multiSelect: false`, options in this order:
  - `Approve <path>` (exact text; `Zatwierdź <path>` in Polish), where `<path>` is the file's path
    relative to the project root, with `/`;
  - `Skip <path>` (`Pomiń <path>`): the file stays a draft and the agent moves on;
  - `Stop` (`Zakończ`): no more approvals in this round.
- After an approve click, the agent runs exactly
  `uv run --script "<plugin root>/scripts/approve.py" "<absolute file path>" --by "<name>"`, with
  nothing chained before or after it, then reports the result in one plain line and asks about the next
  file.
- The name for `--by` is settled once per round, in its own question before the first file: "Approve as
  <git config user.name>? (Recommended)" or the question's "Other" field for another name (asked plainly
  when git has no name). The file questions that follow only approve; a typed answer there never approves.
  *(Builder-check call.)*
- `/zavisha:approve` drops `disable-model-invocation`, so the gate's "What next" can offer
  "Approve the checked files (Recommended)" as an option and start it after the click.
- In Polish, approval stays "zatwierdź"; a commit stays "zapisz w git".

### Guard (code side)

A shell command (Bash or PowerShell) that mentions an approval marker (`approve.py`,
`zavisha_core.approval`, ...) is allowed only when all of these hold; otherwise it is blocked as today.

1. **Shape.** The command is a single approval call: `uv run --script "<...>/scripts/approve.py"
   "<file>" --by "<name>"` with an optional `--note "<text>"`, and no other command: no `;`, `&&`, `||`,
   `|`, `&`, redirection, backticks, `$(`, newline or second marker.
2. **Click.** The hook input has a readable `transcript_path`. Reading backwards from the end, the guard
   finds the latest `AskUserQuestion` result. Its `answers`, kept only where they equal one of the option
   labels offered in that question's `tool_use` input (text typed in "Other" never counts), contain
   exactly one value that is `Approve <path>` or `Zatwierdź <path>`. Other tool results between the click
   and the approval call (for example the task list the desktop app asks for with every call) do not
   matter. These cancel the click: a newer question; a message from the user, whether typed (a user
   record with a text or image item, also next to the `tool_result` of a rejected tool call) or queued
   while the agent works (an `attachment` record of type `queued_command`); and any `Write`, `Edit`,
   `MultiEdit` or `NotebookEdit` call by the agent after the question, whatever its target, so the file
   approved is the one the user saw. Writes through the shell are not checked. *(Changed after the spike
   and after the branch review: see below.)*
3. **Same file.** `<path>`, resolved against the Claude Code project folder or against the Zavisha
   project root found from the command's `<file>` (nearest `.zavisha/config.yml`, else a `knowledge/`
   folder holding the file, as `approve.py` does), is the same file as the command's `<file>`. Claude
   Code may be opened in a folder above the Zavisha project.
4. **Single use.** The question's `tool_use_id` has not been used for an approval before. The guard records
   used ids in `.zavisha/state/approval-clicks.jsonl` (id, file, time) under the Zavisha project root
   (the Claude Code project folder when the file has none) when it allows a call. A second
   approval call in the same message, or a later one, finds the id used and is blocked.
5. **Fail closed.** Any error (no `transcript_path`, unreadable file, unknown record shape) blocks with a
   message that says the click could not be checked and gives the Run-button line as the fallback.
   `guard_hook.py` today allows on unparseable input or an internal error; it now blocks in those cases
   when the raw input text contains an approval marker, and still allows everything else, so a broken
   hook does not stop ordinary work. *(Builder-check call: the deny rules were the backup for this case
   and are going away.)*

When all five hold, the hook does not only stay silent: it answers with `permissionDecision: "allow"` for
that one call, so the user gets no second "Allow this command?" dialog after the click. No allow rule is
added to the settings. *(Builder-check call.)*

A click is used up when the guard allows the call, even if `approve.py` then refuses (for example a
critical gate finding). A refusal means something must be fixed first, and the next attempt asks again.
*(Builder-check call.)*

The rule that blocks an agent from writing `status: approved` into a file stays unchanged: approval
happens only through `approve.py`.

**Protecting the record.** The guard also blocks Write, Edit, MultiEdit and NotebookEdit on the session
transcripts, so an agent cannot add a fake click: `.jsonl` files, and folders named by a session id
(subagent transcripts), under `~/.claude/projects/`, `$CLAUDE_CONFIG_DIR/projects/` and the projects
folder of the `transcript_path` the hook receives, so a moved config folder is covered. Other files
there stay writable: Claude Code keeps its auto-memory in `<project>/memory/*.md` and writes it with
those tools. A shell command is blocked when its text names the current session id or a `.jsonl` path
after a transcripts folder, in Windows, forward-slash or Git Bash (`/c/...`) spelling; listing the
projects folder stays allowed. The same protection covers any `.zavisha/state/` folder, so the list of
used clicks cannot be emptied to replay one.
*(Builder-check call.)* This check matches text, like today's `approve.py` marker: it stops an
agent that follows instructions or makes a mistake, not one deliberately hiding the path. That is the
same strength the guard has today.

### Settings and existing projects

- The deny rules `Bash(*approve.py*)` and `PowerShell(*approve.py*)` would block the call even after a
  valid click (a deny rule wins over a hook). They leave `DENY_RULES`. `Read(raw/**)` stays.
- `merge_settings` gains a list of retired rules that it removes; `/zavisha:upgrade` shows their removal
  in its preview like any other change.
- Until a project is upgraded, its deny rules still block the agent. `/zavisha:approve` then says so in
  one plain sentence and offers "Update Zavisha in this project (Recommended)" (runs `/zavisha:upgrade`) or
  "Approve with the Run button this time" (the current one-line form).

### Other parts

- `session_check.py` self-test: an approval command with no click is still blocked (the existing test
  input has no `transcript_path`, so it stays valid).
- The CLAUDE.md block and the shared "What next" sentence in all skills: approval is no longer the
  exception to "never ask the user to run a command"; it is a click like the others, done by the agent
  after the user's click on that file. The guided-steps bullet and the `skill.user-commands` lint
  exemption are updated to match.
- Docs: `README`, `docs/customization` (EN/PL) describe approval as a click with a guard check.
- Version 0.10.0 in all manifests, with a CHANGELOG entry saying that existing projects need
  `/zavisha:upgrade` to remove the old deny rules.

## Spike result (2026-12-08, desktop app)

Two question clicks in this session. Right after the second, a command read the transcript: the latest
`tool_result` was the question's, with `toolUseResult.answers` holding the exact clicked label, written
about 4 seconds before the next tool ran. After the first click, another tool ran before the read, and its
result was the latest one. So the click is in the record in time, but "the last tool result" is too strict;
rule 2 looks for the latest question answer instead. Whether `permissionDecision: "allow"` suppresses the
permission dialog is checked in the last task, in a session with the default permission mode.

## Risks

- **Record timing.** The guard assumes the click's `tool_result` is already written to the transcript when
  the next tool call's hook runs. A spike checks this first, as a gated first phase, in the desktop app
  (where the user works) and in the CLI: a throwaway hook logs what it sees after a question click, and
  whether `permissionDecision: "allow"` suppresses the dialog. If either does not hold, building stops and
  we come back with the result. *(Builder-check call.)*
- **Record format.** The transcript format is not a published interface. The guard fails closed, so a
  change in format turns approval back into the Run-button line; it never lets an approval through.
- **Subagents.** A subagent's tool call may see the main session's transcript. It still needs a fresh,
  unused click for that exact file, so it gains nothing.
- **Misleading question.** The question text is written by the agent. The option label is fixed and names
  the file, and the summary before it comes from the gate report and the file itself.

## Left to the builder

- How the command is parsed (shell-word splitting for both Bash and PowerShell quoting).
- The exact wording of the guard messages and of the skill steps.
- Test fixtures for the transcript records.
