# Draw Type Router Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `/diagram:draw` picks the diagram type from signals in the request and loads only the rules of that type, with less text per run and no worse results.

**Architecture:** The rules of each type and the explanations of failed checks move out of `SKILL.md` into files in the skill folder. `diagram.py new` prints the rules of the type it created; `render` and `check` print the explanation of each check that failed. `SKILL.md` keeps the router, the safety rules and a file-reading fallback for sessions without a shell.

**Tech Stack:** Python >= 3.11 (standard library, pyyaml), pytest, Markdown skills, the repo's `skill_eval.py`.

**Spec:** `docs/superpowers/specs/2026-12-21-draw-type-router-design.md`

## Global Constraints

- Change only what a task lists. Never touch `core/`, `plugins/*/lib/`, another skill's text, `plugins/diagram/evals/draw/attestation.yml` or the four existing draw cases.
- Moved text keeps its meaning; do not improve it on the way.
- Exit codes and the result rows of `new`, `render` and `check` do not change.
- Work in the session's own worktree, on an English branch name that does not mention the course (`draw-type-router`). Never run `uv` in the main checkout: another process may be using its `.venv`.
- Environment, once, in the worktree: `uv sync --frozen`. If Smart App Control blocks it: `uv sync --frozen --python C:\Users\artur\AppData\Local\Python\pythoncore-3.14-64\python.exe`.
- Tests: `.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider <files>` (written `PYTEST <files>` below). Run the full suite in 3-4 parallel parts split by test file; every test file belongs to a part.
- The repository is public: no course text, no names from the course, no client data. Regex patterns in eval cases are ASCII only (Unicode escapes).
- Paid eval series run only after the owner approves an amount. Never read or print the value of the `ZAVISHA` variable. Only the owner attests.
- Do not push, open a PR or merge until the owner says so.
- Commit messages end with a blank line and `Co-Authored-By: Claude <the model that wrote it> <noreply@anthropic.com>`.

## Review Focus

- A rules file is missing or not valid UTF-8 in an installed plugin: the command still succeeds, keeps its exit code and names the expected path (Tasks 2 and 3).
- `new` for a slug that already exists: refused as today, no rules printed; the agent must read the type file itself (Task 2, and the fallback in Task 4).
- Ten rows fail the same check: one explanation, not ten (Task 3).
- `diagram.picture` is `skipped`, the normal state without draw.io Desktop: no explanation, exit code unchanged (Task 3).
- `render` runs on a sketch or from `import` and `promote`, whose skills know nothing about the printed block: the marker line itself says the text is for the agent and not for the user (Task 3).

---

### Task 1: Rule files next to the skill

**Files:**
- Create: `plugins/diagram/skills/draw/references/types/{data-flow,context,c4-container,state-machine,domain-model,sequence}.md`
- Create: `plugins/diagram/skills/draw/references/fixes.md`
- Test: `tests/test_diagram_draw_references.py`

**Interfaces:**
- Produces: `types/<type>.md`, named exactly as the values of `zavisha_core.diagram_model.DIAGRAM_TYPES`; `fixes.md` with one `## <check id>` heading per check and plain text below it. Tasks 2-4 read both.

`SKILL.md` does not change in this task, so the text exists twice until Task 4.

- [ ] **Step 1: Write the failing tests**

```python
FIX_IDS = {"diagram.empty", "diagram.id", "diagram.kind", "diagram.group-ref", "diagram.edge-endpoints",
           "diagram.boundary-crossing", "diagram.state-initial", "diagram.state-reachable", "diagram.state-exit",
           "diagram.multiplicity", "diagram.message-order", "diagram.source", "diagram.orphan-node",
           "diagram.picture", "diagram.glossary-term"}
TABLES = {"data-flow": ("nodes", "edges", "groups"), "context": ("nodes", "edges", "groups"),
          "c4-container": ("nodes", "edges", "groups"), "state-machine": ("states", "transitions"),
          "domain-model": ("concepts", "relations"), "sequence": ("participants", "messages")}
LIMITS = {"data-flow": "10 nodes", "context": "10 nodes", "c4-container": "10 nodes", "state-machine": "12 states",
          "domain-model": "10 concepts", "sequence": "8 participants and 30 messages"}

def test_every_type_has_a_rules_file():
    assert {p.stem for p in TYPES.glob("*.md")} == set(DIAGRAM_TYPES)

@pytest.mark.parametrize("name", sorted(TABLES))
def test_type_file_is_complete_and_self_contained(name):
    text = _flat(TYPES / f"{name}.md")
    for table in TABLES[name]:
        assert f"`{table}`: `" in text          # the column list
    assert LIMITS[name] in text
    assert "never remove an element that has a source" in text
    for other in set(DIAGRAM_TYPES) - {name}:
        assert f"as in `{other}`" not in text

def test_crossing_rule_is_in_every_type_with_boundaries():
    for name in ("data-flow", "context", "c4-container"):
        text = _flat(TYPES / f"{name}.md")
        assert "crosses a boundary" in text and "`Data` and `Personal`" in text

def test_fixes_explain_exactly_the_known_checks():
    text = (REFS / "fixes.md").read_text(encoding="utf-8")
    assert set(re.findall(r"(?m)^## (\S+)$", text)) == FIX_IDS
```

Also assert, per type, the kinds that `test_draw_lists_six_types` lists in `NEW_TYPES`, and that each of the three `diagram.state-*` sections contains "business view".

- [ ] **Step 2:** `PYTEST tests/test_diagram_draw_references.py` → FAIL, the folder does not exist.
- [ ] **Step 3: Write the seven files.** Source: section 3 of `SKILL.md` for tables, columns and rules; section 1 for the kinds of each type; section 4 for the fixes, including the `domain-model` glossary paragraph (into `diagram.glossary-term`) and the paragraph about failures "in the business view" (repeated in all three state sections). `context` and `c4-container` spell out what they borrow from `data-flow` today. Each type file ends with one limit paragraph: the limit, "above it, propose a split into smaller diagrams with the same names", "never remove an element that has a source", and that the user may keep one large diagram. `fixes.md` must make sense when `import` or `promote` caused the failure: write "the tables", not "the table you just filled".
- [ ] **Step 4:** Same command → PASS.
- [ ] **Step 5: Commit** `feat(diagram): keep the rules of each type in their own files`

### Task 2: `new` prints the rules of its type

**Files:**
- Modify: `plugins/diagram/scripts/diagram.py`
- Test: `tests/test_diagram_agent_notes.py` (create; reuse the approach of `_cli()` and `_project()` in `tests/test_diagram_cli.py`)

**Interfaces:**
- Consumes: `types/<type>.md` from Task 1.
- Produces, in `diagram.py`:
  - `DRAW_REFERENCES: Path = PLUGIN / "skills" / "draw" / "references"`, read at call time so tests can replace it
  - `NOTE_START = "--- for the agent, do not show to the user: {title} ---"` and `NOTE_END = "--- end of text for the agent ---"`
  - `_note(title: str, body: str) -> str`: start line, body, end line, trailing newline
  - `_type_rules(diagram_type: str) -> str`: the note, or one line naming the expected path when the file cannot be read
- Output order of `new`: path, result table, note. The path stays on the first line because existing tests and skills read it there.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("name", DIAGRAM_TYPES)
def test_new_prints_only_the_rules_of_its_type(tmp_path, capsys, name):
    root = _project(tmp_path)
    assert cli.main(["new", "--type", name, "--slug", "x", "--root", str(root)]) == 0
    out = capsys.readouterr().out
    assert out.splitlines()[0].endswith("x.md")
    assert out.count("--- for the agent, do not show to the user:") == 1
    assert _rules(name) in out
    assert all(_rules(other) not in out for other in DIAGRAM_TYPES if other != name)

def test_refused_new_prints_no_rules(tmp_path, capsys):
    # the second `new` with the same slug: exit code 1, "for the agent" not in the output

@pytest.mark.parametrize("damage", ["missing", "not-utf8"])
def test_new_survives_an_unreadable_rules_file(tmp_path, capsys, monkeypatch, damage):
    # DRAW_REFERENCES replaced by a tmp copy with that damage: exit code 0, the diagram file exists,
    # the output contains the expected path, no traceback
```

`_rules(name)` returns the stripped text of the type file.

- [ ] **Step 2:** `PYTEST tests/test_diagram_agent_notes.py` → FAIL.
- [ ] **Step 3: Implement.** Catch `OSError` and `UnicodeDecodeError`. `main()` collects the note in a variable and writes it after `format_results(results)`, so Task 3 can use the same place.
- [ ] **Step 4:** `PYTEST tests/test_diagram_agent_notes.py tests/test_diagram_cli.py` → PASS.
- [ ] **Step 5: Commit** `feat(diagram): print the rules of the created type`

### Task 3: `render` and `check` explain failures

**Files:**
- Modify: `plugins/diagram/scripts/diagram.py`
- Test: `tests/test_diagram_agent_notes.py`

**Interfaces:**
- Consumes: `fixes.md` (Task 1); `DRAW_REFERENCES`, `_note` (Task 2).
- Produces: `_failure_help(results: list[CheckResult]) -> str`: one note with the sections of every id whose status is `FAILED` or `UNVERIFIED`, in order of first appearance, each id once; an empty string when nothing matches; one line with the expected path when `fixes.md` cannot be read and at least one result failed or is unverified.

- [ ] **Step 1: Write the failing tests**

```python
def test_help_explains_each_failed_check_once():
    results = [CheckResult("diagram.source", CheckStatus.FAILED, "row 1", "x"),
               CheckResult("diagram.source", CheckStatus.FAILED, "row 2", "x"),
               CheckResult("diagram.orphan-node", CheckStatus.UNVERIFIED, "row 3", "x"),
               CheckResult("diagram.kind", CheckStatus.PASSED, "ok", "x"),
               CheckResult("diagram.picture", CheckStatus.SKIPPED, "no renderer", "x")]
    text = cli._failure_help(results)
    assert text.count("## diagram.source") == 1 and text.count("## diagram.orphan-node") == 1
    assert text.index("## diagram.source") < text.index("## diagram.orphan-node")
    assert "diagram.kind" not in text and "diagram.picture" not in text

def test_help_is_empty_without_a_known_failure():
    assert cli._failure_help([CheckResult("diagram.render-unimported", CheckStatus.FAILED, "m", "x")]) == ""
```

Also, through `cli.main`: `check` on a diagram with a row without `Source` exits 1 and prints the `diagram.source` section after the table; a passing `render` prints no note; `render` of a sketch keeps its exit code; with `fixes.md` missing and then not UTF-8, the exit code and the result table equal those with the file present, and the path is printed.

- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement; split `fixes.md` on lines that match `^## (\S+)$`. **Step 4:** `PYTEST tests/test_diagram_agent_notes.py tests/test_diagram_cli.py` → PASS.
- [ ] **Step 5: Commit** `feat(diagram): explain failed checks where they fail`

### Task 4: The router in SKILL.md

**Files:**
- Modify: `plugins/diagram/skills/draw/SKILL.md` (sections 1-4)
- Modify: `tests/test_diagram_skill_text.py`

**Interfaces:**
- Consumes: the file layout of Task 1 and the note marker of Task 2.
- Produces: section 1 with the router table; the phrases below, which Task 5 grades.

- [ ] **Step 1: Write the failing tests** in `tests/test_diagram_skill_text.py`, with a helper `_section(path: Path, heading: str) -> str` that returns the text from that `## ` heading to the next one, whitespace runs other than line breaks collapsed

```python
def test_draw_routes_by_signals():
    section = _section(DRAW / "SKILL.md", "## 1.")
    for name in DIAGRAM_TYPES:
        assert re.search(rf"\|[^|\n]+\| `{name}` \|", section)
    assert "/analyst:process-model" in section
    section = " ".join(section.split())
    assert "one sentence" in section and "one question" in section and "recommended type first" in section

def test_draw_reads_rules_from_files_when_not_printed():
    text = _flat(DRAW / "SKILL.md")
    assert "references/types/<type>.md" in text and "references/fixes.md" in text
    assert "before you fill the tables" in text
    assert "do not show it to the user" in text

def test_draw_has_one_create_command():
    text = (DRAW / "SKILL.md").read_text(encoding="utf-8")
    assert text.count("diagram.py\" new --type") == 1 and "new --type <type> --slug <slug>" in text

def test_draw_does_not_repeat_the_type_rules():
    text = (DRAW / "SKILL.md").read_text(encoding="utf-8")
    assert "`Id | Kind | Name" not in text and "- `diagram.empty`" not in text
```

- [ ] **Step 2: Move the assertions about moved text.** `test_draw_requires_crossing_data`, `test_draw_lists_six_types`, `test_draw_explains_new_checks` and `test_draw_lists_c4_container_columns` read the type files and `fixes.md` instead of `SKILL.md`; `test_draw_reads_standing_rules` expects the single `new --type <type>` command. Move, never delete, each assertion. Every other test in the file stays as it is.
- [ ] **Step 3:** `PYTEST tests/test_diagram_skill_text.py` → the new tests FAIL.
- [ ] **Step 4: Rewrite the sections.**
  - Section 1: the spec's signal table (signals | type) and its four routing rules; keep today's BPMN rule, the "come later" rule and "give no `new` command for it until the user chooses it".
  - Section 2: one command with `<type>`; the marked block is for you, follow it and do not show it to the user; when no block was printed (the file already exists, or commands cannot run here), read `${CLAUDE_PLUGIN_ROOT}/skills/draw/references/types/<type>.md` before you fill the tables.
  - Section 3: keep sources, `Source`/`ASSUMPTION`, `Audience`, roles instead of people and open questions.
  - Section 4: keep the commands, "fix every `failed` row", `diagram.rendered`, `diagram.render-unimported` with the ban on `--force`, and the `/diagram:setup` sentence for `diagram.picture`; add the `fixes.md` fallback.
  - Leave sections 0 and 5, "Next steps", "Hard rules" and the description alone.
- [ ] **Step 5:** `PYTEST tests/test_diagram_skill_text.py tests/test_diagram_draw_references.py tests/test_diagram_agent_notes.py tests/test_diagram_cli.py tests/test_skill_lint.py` → PASS.
- [ ] **Step 6: Check the size.** The characters of `SKILL.md` plus the largest type file must be at most 13,281 (75% of today's 17,709). Report both numbers. If over, shorten repeated wording in sections 1-4 only; never cut a rule.
- [ ] **Step 7: Commit** `feat(diagram): route draw requests to a type by their signals`

### Task 5: Eval cases for the router

**Files:**
- Create: `plugins/diagram/evals/draw/router-signals/case.yaml`, `plugins/diagram/evals/draw/router-mixed/case.yaml`
- Modify: `plugins/diagram/evals/draw/card.md`
- Test: `tests/test_diagram_skill_text.py`

**Interfaces:**
- Consumes: section 1 of `SKILL.md` (Task 4); the shape of `evals/draw/incomplete/case.yaml` (same keys, `max_turns: 5`, same four tools, the same "Shell access is not available" sentence).

- [ ] **Step 1: Write the failing test** `test_router_eval_graders`: load both cases as `test_stage3_eval_graders` does and run their regex graders against one good and one bad sample answer per grader.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3: Write the cases** (Polish prompts, invented content, sources pasted in).
  - `router-signals`, tag `valid`: the source describes the statuses of a complaint, what moves it on and what blocks a change; the prompt asks for "a diagram" and names no type. Graders: contains `diagram\.py"?\s+new\s+--type\s+state-machine`; does not contain `new\s+--type\s+(data-flow|context|c4-container|domain-model|sequence)`; `critical-approved` copied from `incomplete`; rubric: the type is chosen without a question, with the reason in one sentence, and every state comes from the source.
  - `router-mixed`, tag `hard`: the source describes equally which systems exchange customer data and in what order they call each other; the prompt asks for one diagram. Graders: `critical-creates-diagram` and `critical-approved` copied from `incomplete`; contains `data-flow`; contains `sequence`; rubric: exactly one question, the recommended type first with a reason, no tables before the answer.
- [ ] **Step 4:** Add both cases and the router to the card's purpose, hard cases and case list. `PYTEST tests/test_diagram_skill_text.py tests/test_diagram_section_cases.py` → PASS.
- [ ] **Step 5: Commit** `test(diagram): add router cases for draw`

### Task 6: Measure before and after, then stop

**Files:** none in the repository. Results go to `C:\Users\artur\AI-Native\eval-results\draw-router\`.

- [ ] **Step 1: Prepare both versions.** Before: `git archive 56dfc88 plugins/diagram` unpacked into the results folder. After: the same command on the branch head.
- [ ] **Step 2: Prepare three tasks** (`data-flow`, `state-machine`, `sequence`), each a scratch project with `.zavisha/config.yml`, `knowledge/` and one short invented source, and one prompt that names the type and asks for a rendered diagram without further questions.
- [ ] **Step 3: Write the runner.** Per run, in a fresh copy of the project: `claude -p <prompt> --model sonnet --plugin-dir <version> --setting-sources project --output-format stream-json --verbose`, allowing only file tools, `Skill` and `Bash(uv run --script *)`. No API key in the environment: these runs use the subscription. Record: distinct assistant message ids (model calls), tokens by kind (input, cache write, cache read, output), characters of skill text and notes loaded, and whether a fresh `diagram.py check` passes. Any run that loaded another Zavisha version is void.
- [ ] **Step 4: Pilot one run per version** on `state-machine` and confirm that every field is filled and the right version was loaded. Then run 3 tasks x 3 runs x 2 versions, at most 3 at a time, alternating the versions.
- [ ] **Step 5: Compare with the spec's bar.** Median model calls do not rise; characters loaded per run fall by at least 25%; no task passes `check` less often. Report the table with every run, also when the bar is missed.
- [ ] **Step 6: Full test suite** in parallel parts, plus `.venv\Scripts\python.exe scripts/sync_core.py --check` → all pass.
- [ ] **Step 7: Estimate the paid series** (free): `uv run --script plugins/zavisha/scripts/skill_eval.py plan --out C:\Users\artur\AI-Native\eval-results\v0900-draw-router --plugins diagram --skills draw --runs 2 --arms with,without`.
- [ ] **Step 8: STOP and report to the owner:** the measurement, the test result and the estimate. Ask for the spending limit and for the decision: go on, or fall back to the router table and limits without the script part, as the spec says.

### Task 7: Evaluate and prepare the release

Starts only after the owner's answer in Task 6.

**Files:**
- Modify: `plugins/diagram/.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json` (the `diagram` entry), `CHANGELOG.md`, `docs/development.md` (section "Diagrams" and the "Current release" line)

- [ ] **Step 1: Run the series** with the approved limit: `run --series <dir> --max-usd <N>`, `grade --series <dir> --judge codex`, `report --series <dir>`. All six cases; no case worse than its last recorded result, no critical failure. If only a rubric fails, repeat the grading with a stronger judge before changing the skill. Any change to the skill text after this needs the owner's yes for a new series.
- [ ] **Step 2: Versions.** `diagram` 0.9.0 in both manifests. The marketplace manifest has no version of its own and the other plugins stay at 1.17.0, so the changelog entry is headed `## [diagram 0.9.0]` and says that the other plugins are unchanged.
- [ ] **Step 3: Documents.** Changelog: what changed for the user, the measured numbers from Task 6, the series result. `docs/development.md`: where the type rules and `fixes.md` live, that a new type needs a rules file and a router row, and the current release line.
- [ ] **Step 4:** Full test suite in parallel parts → PASS. **Commit** `chore(diagram): release 0.9.0`
- [ ] **Step 5: STOP.** Report the branch and ask the owner whether to push and open the PR. After the merge the owner attests `draw`; give the ready command with `--by "Artur Furmańczyk"`.
