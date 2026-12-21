# `/diagram:draw`: a type router with rules printed on demand (design)

Date: 2026-12-21. Status: approved by the owner on 2026-12-21. The approach was chosen in the conversation of
2026-12-21 ("Tak, pilotaż na draw"). Size: small change.

## Intent

`draw` loads the rules of all six diagram types and the explanations of all check failures every time, although a
run uses one type and usually few failures. It also lists what each type is, but not which signals in the material
point to it or what to do when they are mixed. The pilot fixes both in one skill. If it works, the same pattern
goes to other skills that branch.

## Goals

- `SKILL.md` holds a short router and the rules common to every type.
- The rules of the chosen type reach the model in the output of `diagram.py new`, a command every new diagram
  already runs. No extra model call in that path.
- The explanation of a failure appears next to the failure, only when it happens.
- Each type has a readability limit.
- Measured results decide whether the pattern goes further.

## Non-goals

- New diagram types or features (`alt`/`loop`, ERD, activity, components): a later stage.
- Changes to `promote`, `import`, `sketch` or any other skill.
- A script that chooses the type: the model reads the material and chooses.
- Changes in `core/`: they would force a new version of every plugin.
- An automatic check of the readability limits, for the same reason.

## Approaches

1. **Rules in reference files read after the choice.** Simple, but every run gets one more model call, which
   re-reads the whole session context. In long sessions this is likely to cost more than the shorter skill saves.
2. **Rules printed by the script (chosen).** Same split into files, but the text arrives in the result of a command
   that runs anyway. Needs a small change in `diagram.py` and a fallback.
3. **Only shorten the current text.** Least work, but it gives no router and no pattern for other skills.

## Design

### Router (section 1 of `SKILL.md`)

| Signals in the request or the source | Type |
|---|---|
| data passed between people and systems, personal data, trust boundary | `data-flow` |
| the system as a whole, who uses it, neighbouring systems | `context` |
| applications, databases and technologies inside one system | `c4-container` |
| statuses of one object, "can go from … to …", what blocks a change | `state-machine` |
| terms, "has many", "belongs to", relations between concepts | `domain-model` |
| request and response, who calls whom, order in one scenario | `sequence` |
| process, lanes, tasks, gateways, BPMN | none: `/analyst:process-model`, no file |

Decision rules:

1. The user named a type of this skill: use it.
2. The signals point to one type: choose it and give the reason in exactly one sentence that names every signal of that row found in the source.
3. The signals point to two or more types: stop and ask one question, with the recommended type first; no command,
   tables or file before the answer. A request for "one diagram" does not choose the type (added after the first
   evaluation series, where the skill chose by itself).
4. The user wants several views: one diagram per view, with the same names in all of them.

The current rules for BPMN and for features that "come later" stay.

### Files

All new files are inside `plugins/diagram/skills/draw/`, because the attestation digest covers only the skill's
folder. A later change of a rule then makes the attestation stale, as it should.

- `references/types/<type>.md`, six files: tables, columns, kinds, type-specific rules, readability limit. The
  current text moves without a change of meaning. `context` and `c4-container` are complete on their own; they do
  not refer to `data-flow`.
- `references/fixes.md`: one `## <check id>` section per failure explained today.

### Script (`plugins/diagram/scripts/diagram.py` only)

- `new`: after a successful creation, prints the type's file between two marker lines that name it as instructions
  for the agent. Output on failure does not change.
- `render` and `check` with `--explain`: after the results, print the `fixes.md` section of each `failed` or `unverified` id, once
  per id. An id without a section prints nothing. Only `draw` passes `--explain` (added after the review): `import`,
  `promote` and `sketch` show the output unchanged, so they must not receive text for the agent.
- Exit codes and the result rows do not change. A missing rules file never fails the command: the script prints one
  line with the path it expected.

### Fallback

`SKILL.md` says: when `new` printed no rules (the file already exists, or commands cannot be run), read
`references/types/<type>.md` before filling the tables; when a failure has no explanation, read its section in
`references/fixes.md`. This path costs one more call, and the evals need it: their cases have no shell.

### What stays in `SKILL.md`

Standing rules first, sources, `Source` / `ASSUMPTION` / `Audience`, roles instead of people, open questions,
`diagram.rendered`, `diagram.render-unimported` and the ban on `--force`, where the files are, next steps and all
hard rules. The six `new` command blocks become one with `<type>`. "Show the output unchanged" gets one exception:
the marked instructions for the agent are not shown to the user.

### Readability limits

Text in the type files, my proposed values: `sequence` 8 participants and 30 messages; `state-machine` 12 states;
the other types 10 nodes or concepts. Above the limit the skill proposes a split into several diagrams. It never
drops a sourced element to fit, and the user may keep one large diagram.

## Tests and evaluation

- Script tests, written first: `new` prints the rules of the requested type and of no other; a refused `new`
  prints none; `render` and `check` print only the sections of ids that occurred, once; a missing file does not
  change the exit code.
- Text tests: every type has a file; every id explained today has a section; phrases that moved are checked in
  their new place; the safety phrases must still be in `SKILL.md`.
- The four existing eval cases stay unchanged. Two new ones: `router-signals` (statuses described, no type named:
  `state-machine` with a reason) and `router-mixed` (one question, no file created before the answer).
- The evals exercise the fallback, not the printed output. The printed path is checked by the script tests and by
  live runs in Claude Code.

## Measurement and decision

Before and after, on the same three tasks (`data-flow`, `state-machine`, `sequence`), same model, three runs each in
a scratch project: number of model calls, tokens by kind from the session record, and whether `render` passes.

Expected: about 17,700 characters today; about 4,200 of type rules and 2,700 of failure explanations move out, and
one type's rules come back. The net saving is roughly 5,000 to 6,000 characters, or 1,500 to 2,000 tokens, for each
later call in the session. This is an estimate, and small next to a typical session context.

The pattern goes to other skills only when:

- no eval case is worse than today and there are no critical failures;
- the median number of model calls does not rise;
- the text loaded in a run is at least 25% smaller.

Otherwise only the router table and the limits are kept if they help quality, and the script part is dropped.

## Release

`diagram` 0.9.0 in its manifest and the marketplace manifest, `CHANGELOG.md`, `docs/development.md`, one pull
request. The attestation of `draw` becomes stale; the owner attests it after the evaluation. The paid evaluation
starts only after the owner accepts a cost ceiling.

## Left to the builder

The wording of the marker lines, how `fixes.md` is parsed, names of functions and tests.
