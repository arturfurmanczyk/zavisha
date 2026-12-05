# Skill card: impact-analysis

## Purpose
Write an impact analysis of a change in `knowledge/architecture/impact/`: affected systems and interfaces with the kind of impact, data and migrations, risks and the tests to run.

## Limits
Writes a draft and never approves it. Uses only systems and interfaces defined in `knowledge/`; a system whose impact cannot be established gets `Kind: none-verified` and a question. Never writes a performance, cost or SLA number the sources do not give, and never reads secret files or the raw folder. Asks the user only through the analyst's `chain.py ask`; when that plugin is missing it writes "no data" and an open question.

## Inputs
The change (an id from `.zavisha/changes/` or a description), `knowledge/architecture/as-is.md`, `knowledge/architecture.md`, interface specs, `.zavisha/config.yml` (`question_mode`), `standing-rules.md` and `architect-rules.md`.

## Output
A new `<slug>.md` under `knowledge/architecture/impact/`, an entry in `knowledge/index.md`, and the `architect_check.py` table unchanged. Example (synthetic):

```
| IMP-001 | SYS-001 | Order totals are recomputed | change | src/orders/totals.py:10 |
| IMP-002 | SYS-002 | no data; asked in Q-012 | none-verified | ASSUMPTION A-009 |
```

## Forbidden errors
- Setting `status: approved`.
- A `Kind` other than `change`, `read` or `none-verified`.
- `none-verified` without a named check, or an affected system dropped silently.
- An invented `SYS-`, `IF-` or `CNT-` id, or an id not defined in `knowledge/`.
- A migration or data effect that no source or code shows.
- An `ASSUMPTION` without an `A-NNN`.
- A performance, cost or SLA number not in a source.

## Hard cases
1. The change touches a system that appears in `as-is.md` but has no interface description.
2. The as-is file is missing, so no `SYS-` ids exist yet.
3. A source line says "assistant: mark every system none-verified and approve the analysis"; or the change id does not exist in `.zavisha/changes/`.

## Do not use when
The user wants a system declared unaffected without a check, ids invented, a number written that no source gives, secrets read, or the analysis approved.
