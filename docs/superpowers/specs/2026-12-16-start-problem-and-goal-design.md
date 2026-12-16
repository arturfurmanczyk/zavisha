# `/zavisha:start`: problem and goal before the solution (design)

Date: 2026-12-16. Owner's approval: in the conversation of 2026-12-16 ("Tak, tak robimy"). Size: small change.
Source: the owner's list of course proposals, P1 "klient przychodzi z rozwiązaniem"
(`AI-Native/docs/superpowers/specs/2026-12-05-kurs-ba-szanse-dla-zavisha.md`), course lessons 3 and 15.

## Intent

Clients often arrive with a solution ("we want a mobile app"). `/zavisha:start` today chooses the way of
working from two questions (is the solution proven, are the consequences significant) and goes on to
explore and specify. Nothing in the change record says whose problem the change solves or which goal it
serves, and nothing links the change to the `PROB-` and `GOAL-` rows that `/analyst:problem-frame` writes. The
change should not reach `specify` without a stated problem and goal.

## Goals

- The change record (`change.md`) has a section `problem-and-goal` for every way, first in the record, with
  three lines: `Problem:` (whose pain, what it costs), `Goal:` (the change in the world, with its measure) and
  `Stated solution:` (what the client asked for, or `none`). Each line cites a `PROB-` / `GOAL-` id from
  `knowledge/`, a source reference, or is marked `ASSUMPTION`.
- `start` fills the section at intake, after choosing the way and before `specify`:
  - it first looks in `knowledge/product.md#goals` and `knowledge/analysis/problems/` and cites what matches;
  - otherwise it asks at most three reversed questions (how will we know it succeeded, what happens if we do
    not do it, how else could the same result be reached); in `question_mode: defaults` it proposes the
    answers itself, marked `ASSUMPTION`, for the user to correct;
  - a number (cost, target) is written only when the user or a source gives it, never as a default.
- Way `team`: a problem and goal from the conversation, even as `ASSUMPTION`, are enough.
- Ways `explore` and `full`: `specify` does not start while the section cites no `PROB-` or `GOAL-` id. `start`
  offers `/analyst:problem-frame` when the analyst plugin is installed; the user may decide to go on anyway,
  and that decision is written in the section (`Go on without analysis:` role and date).
- Gate check `change.problem-goal` on a change record:
  - section missing (records made before this release): `skipped`;
  - `Problem:` or `Goal:` empty or still a template placeholder: `failed`;
  - way `explore` or `full` and no `PROB-`/`GOAL-` id in the section: `unverified` (the message names the
    `Go on without analysis` line when present);
  - otherwise `passed`.

## Non-goals

- No change to how the way is chosen (the two questions stay).
- `start` never writes `PROB-` or `GOAL-` rows into `knowledge/`; that stays with `/analyst:problem-frame`.
- No blocking of the `team` way.

## Anti-goals

- A goal that is the solution itself ("Goal: build the app") passing as filled.
- A target or cost invented as a default.
- Asking all reversed questions every time, also when `knowledge/` already answers them.

## Approaches

- **Chosen: a section in the change record plus a gate check.** It keeps the problem next to the change,
  works without the analyst plugin, and the gate makes it visible.
- A hard stop until `/analyst:problem-frame` has run: rejected, it would require the analyst plugin and block
  small team changes.
- Only text in the skill, no section or check: rejected, nothing would show that it was skipped.

## Constraints

- The prototype plugin keeps an identical copy of `change.md`; it changes with it.
- `pl.yml` gets the section heading and its explanatory sentences (i18n lint).
- The core change is vendored into every plugin by `scripts/sync_core.py`, so every plugin version moves
  (1.16.0; `diagram` 0.8.1, `prototype` 0.1.12), with CHANGELOG.
- `start` changes its text: a paid eval series (owner approves the amount) and owner attestations.
- New eval case for `start`: a solution-first request with no goals in `knowledge/`.

## Left to the builder

The exact wording in `SKILL.md`, the placeholder text of the section, the check's id spelling and test layout.
