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

## Three modes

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

`SPEC-developer` or `SPEC-developer-ai` follows the way of working; both may be used in one estimate.

## The proposal

One table:

| Specialisation | Work items it is needed for | Why |
|---|---|---|

Below it, the specialisations considered but not marked, each with a one-line reason, so that the user sees whom to add.

## Work that fits nobody

Suggest a new specialisation by name. Add it only after the user agrees. In automatic mode use the closest one from the
list and say so in the summary.

## A later change

The user may add or remove a specialisation, or move work from one to another, at any time before the round is frozen.
Only the affected rows become `proposed` again. Use these commands, each with all its options:

```
uv run --script "${CLAUDE_PLUGIN_ROOT}/scripts/estimate.py" effort set --slug <slug> --item WI-001 --role SPEC-tester --proposed "<low / likely / high>" --reason "<what the range depends on>"
uv run --script "${CLAUDE_PLUGIN_ROOT}/scripts/estimate.py" effort replace --slug <slug> --items WI-001,WI-002 --from SPEC-developer --to SPEC-developer-ai
uv run --script "${CLAUDE_PLUGIN_ROOT}/scripts/estimate.py" effort remove --slug <slug> --items WI-001,WI-002 --role SPEC-designer
```

## What is never automatic

Only specialisations are chosen automatically, in every mode. Hours are never confirmed automatically: they wait for a
person's answer. Zavisha never fills in, proposes or looks up a rate.
