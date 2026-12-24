# Estimate: specialisations in the effort skill (after run 1)

| Criterion | Meaning |
|---|---|
| AC-36 | both skills choose specialisations in the same three modes, and never confirm hours or name a rate |

## Task 1: The shared choice of specialisations and the effort skill

```yaml
id: SK1
title: Write the shared rules for choosing specialisations and use them in the effort skill
level: hard
files: [plugins/estimate/references/specialisations.md, plugins/estimate/references/estimate-rules.md, plugins/estimate/skills/effort/SKILL.md, plugins/estimate/evals/effort/card.md, tests/test_estimate_specialisation_text.py]
protected: [tests/test_estimate_skill_text.py, tests/test_estimate_skill_text_2.py, tests/test_skill_lint.py, tests/test_scaffold.py]
check: ["uv run python -m pytest -q tests/test_estimate_specialisation_text.py tests/test_estimate_skill_text.py tests/test_estimate_skill_text_2.py tests/test_skill_lint.py tests/test_scaffold.py"]
criteria: [AC-36]
```

Read `docs/superpowers/plans/2026-12-24-estimate-0-conventions.md`, the section "Specialisations" of the design, the
files to change, `tests/test_estimate_skill_text.py` (every phrase it pins must stay) and
`plugins/estimate/scripts/estimate.py` first. No em dashes. Write commands as the skill does
(`uv run --script "${CLAUDE_PLUGIN_ROOT}/scripts/estimate.py" ...`).

`references/specialisations.md`, read by `effort` and `past-work`:

- The list comes from `specialisations list`; own ones are added with `specialisations add --code SPEC-x --name "..."`,
  never by editing the config by hand, and never written into `knowledge/domain.md`.
- Three modes: **suggested** (default: detect, show, the user accepts with one click or corrects), **automatic** (only when
  the user asks; used without a question and shown in the summary), **manual** (the user asks or picks "I will choose
  myself"; the full list, Zavisha proposes nothing).
- Detection goes item by item, by what was done (requirements and process descriptions, architecture decisions, code,
  tests, screens, deployment), not by who or what did it; work done entirely with Claude Code is still split.
  `SPEC-developer` or `SPEC-developer-ai` follows the way of working; both may be used.
- The proposal is one table: specialisation, the work items it is needed for, why. Below it the specialisations considered
  but not marked, each with a one-line reason.
- Work that fits nobody: suggest a new specialisation by name; add it only after the user agrees; in automatic mode use the
  closest one and say so in the summary.
- A later change: `effort set`, `effort replace --from --to`, `effort remove` (give each with all its options); only the
  affected rows become proposed again.
- Only specialisations are chosen automatically. Hours are never confirmed automatically, and Zavisha never fills in,
  proposes or looks up a rate.

`estimate-rules.md`: where it speaks of `ROLE-`/`STK-` ids and of rates per role, add that a specialisation code `SPEC-`
counts as a role (keep the words "per role only"), and that a person is written as a role or specialisation, never a name.

`effort/SKILL.md`: step 1 reads `references/specialisations.md`; step 4 chooses specialisations from the requirements by
it, beside roles the project already defines (a `Role` is a `ROLE-`/`STK-` id of `knowledge/` or a specialisation code;
never invent an id); `--by` takes the role or specialisation of the person who answered; rates may be keyed by codes; when
`status` shows "basis: past work", stop and point to `/estimate:past-work`. Keep the "What next" paragraph unchanged.
Card: the new hard case (the specialisation suggestion, case `specialisations`), listed under eval cases.

The new test asserts these rules by key words (case-insensitive, whitespace collapsed), that `effort` names the reference,
and that every command in the reference exists (reuse `_problems` and `_parser` from `test_estimate_skill_text.py`, loaded
as `test_estimate_skill_text_2.py` does).
