# Choosing specialisations

Read by `effort` and `past-work`. A specialisation (code `SPEC-...`) says what kind of work a row needs, not who did it.
The rules for numbers in `estimate-rules.md` hold here too.

## The list

The list, built-in and the project's own, comes from this command:

```
uv run --script "${CLAUDE_PLUGIN_ROOT}/scripts/estimate.py" specialisations list
```

An own specialisation is added only with this command:

```
uv run --script "${CLAUDE_PLUGIN_ROOT}/scripts/estimate.py" specialisations add --code SPEC-x --name "..."
```

Never edit the config by hand for this, and never write a specialisation into `knowledge/domain.md`: that file describes
the roles of the client's business.

## How the choice is made

- **Suggested** (default, when nothing else was said): detect, show the proposal, and the user accepts it with one click
  or corrects it. Offer as options to click: accept, correct, "I will choose myself".
- **Automatic** (only when the user asks, for example "choose automatically"): the detected choice is used without a
  question and shown in the summary.
- **Manual** (the user asks, or picks "I will choose myself"): show the full list and use what the user picks. Zavisha
  proposes nothing.

This question is asked directly, not through `chain.py`, and does not count toward any question limit. In
`question_mode: defaults` do not ask it: use the detected choice as in the automatic mode, and say in the summary that
nobody has confirmed it yet and that it can still be changed.

## Detection

Go item by item. For each work item name the specialisations it needs, judging by what was done: requirements and
process descriptions, architecture decisions, code, tests, screens, deployment. Who or what did the work does not count:
work done entirely with Claude Code is still split this way.

## Mode of each specialisation

Each specialisation in an estimate has one of three modes in a scenario:

| Mode | Code | Polish name | Who does the work |
|---|---|---|---|
| without AI | `SPEC-analyst` | bez AI | the person does all of it |
| with AI's help | `SPEC-analyst+ai` | z pomocą AI | the person does it, faster with AI |
| AI-Native | `SPEC-analyst+native` | AI-Native | a person instructs, checks, corrects and answers for the result; AI does most of the work |

- In every mode only hours of people count. Time an agent works alone is not an hour of work.
- The endings `+ai` and `+native` work for every specialisation, also the project's own.
- `ROLE-` and `STK-` rows have no mode and belong to every scenario.
- A person (`--by`, `--owner`, the role of a piece of feedback, the work log) takes a code without an ending. A rate is
  not a person: its key may carry an ending.

Choosing: the mode is one more column of the proposal, so there is still one question and one click.

- Suggested default: developer and tester AI-Native, everyone else with AI's help. Say that it is an assumption.
- What the user or a source says about the team comes first.
- The user may change single modes or name a whole mix: "all without AI", "the analyst by hand, the rest AI-Native".
- In the automatic mode and in `question_mode: defaults` use the suggested default without a question; the summary shows
  it and says that nobody confirmed it.

## The proposal

One table:

| Specialisation | Mode | Work items it is needed for | Why |
|---|---|---|---|

Below it, the specialisations considered but not marked, each with a one-line reason, so that the user sees whom to add.

## Work that fits nobody

Suggest a new specialisation by name. Always propose a concrete name and code in the same answer, for example
"lawyer, `SPEC-lawyer`", and ask whether to add it. Never only offer to think of one. Add it only after the user agrees.
In automatic mode use the closest one from the list and say so in the summary, together with the name and code that
could be added.

## A later change

The user may add or remove a specialisation, or move work from one to another, at any time before the round is frozen.
Only the affected rows become `proposed` again. A specialisation that is new to the estimate also needs its mode in
every scenario: `scenario set --name <scenario> --mode SPEC-x=<mode>`. Use these commands, each with all its options:

```
uv run --script "${CLAUDE_PLUGIN_ROOT}/scripts/estimate.py" effort set --slug <slug> --item WI-001 --role SPEC-tester+native --proposed "<low / likely / high>" --reason "<what the range depends on>"
uv run --script "${CLAUDE_PLUGIN_ROOT}/scripts/estimate.py" effort replace --slug <slug> --items WI-001,WI-002 --from SPEC-developer+ai --to SPEC-architect+ai
uv run --script "${CLAUDE_PLUGIN_ROOT}/scripts/estimate.py" effort remove --slug <slug> --items WI-001,WI-002 --role SPEC-designer+ai
```

## Scenarios

An estimate starts with one scenario, called "main", written with `scenario set --name main` after the rows. Say in one
sentence that two more scenarios can be compared; do not ask.

- A scenario has a short name and one mode for each specialisation used. At most three. The user may add, change or
  remove one at any time before the round is frozen.
- The list of works, the specialisations and the reasons for leaving work out are shared. Scenarios with the same mode
  share the row, so only rows in modes new to the estimate are proposed and confirmed.
- Adding a scenario removes no rows. Rows in a mode that no scenario uses yet are kept for the next one; `check` fails
  while such a row is left over.
- To change a mode: run `scenario set` with `--preview`, say which rows will be removed and which are needed, propose the
  new ones with `effort set` (never carry hours over), then run `scenario set`. Add `--remove-confirmed` only after the
  user agreed to remove confirmed rows.
- `effort replace` does not move hours between two modes of one specialisation.
- To stop using a specialisation on an item, remove its row in every mode.
- Other costs belong to all scenarios or to named ones (`scenario cost`). AI tools (subscriptions, use of models) are
  such a cost in the scenarios that use AI: ask once; without a price from the user or a source write `no data`.
- A cost named for every scenario that exists becomes a cost of all, also of one added later. So after a scenario is
  added, run `scenario cost` again for every cost that does not belong to it, AI tools first.
- Removing a scenario removes its own costs; say which first (`scenario remove` with `--preview`).
- The main scenario is what the estimate says wherever one number is needed. `scenario main` changes it, in an effort
  estimate only before approval.
- A scenario with missing rows is incomplete: approval is refused and exports are drafts. `scenario list` shows the
  hours of each scenario and its missing rows. It compares items that have a row in at least one mode, so first
  propose the hours of a new item in one mode.

The commands, each with all its options (a mode is `without-ai`, `ai` or `native`; `--names` takes scenario names
separated by commas, or `all`):

```
uv run --script "${CLAUDE_PLUGIN_ROOT}/scripts/estimate.py" scenario list --slug <slug>
uv run --script "${CLAUDE_PLUGIN_ROOT}/scripts/estimate.py" scenario set --slug <slug> --name main --mode SPEC-analyst=ai SPEC-developer=native --preview --remove-confirmed
uv run --script "${CLAUDE_PLUGIN_ROOT}/scripts/estimate.py" scenario remove --slug <slug> --name "<name>" --preview --remove-confirmed
uv run --script "${CLAUDE_PLUGIN_ROOT}/scripts/estimate.py" scenario main --slug <slug> --name "<name>"
uv run --script "${CLAUDE_PLUGIN_ROOT}/scripts/estimate.py" scenario cost --slug <slug> --cost COST-001 --names "<name>,<name>"
```

Leave out `--preview` to make the change, and `--remove-confirmed` unless the user agreed.

## What is never automatic

Only specialisations and their modes are chosen automatically. Hours are never confirmed automatically: they wait for a
person's answer. This skill names no rate; for market rates point to `/estimate:market-rates`. Rates come from a person
or a source.
