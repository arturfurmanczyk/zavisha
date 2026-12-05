# Skill card: tech-debt

## Purpose
Write the technical debt register `knowledge/architecture/tech-debt.md`: items with evidence, impact and effort as `S|M|L`, and a MoSCoW priority.

## Limits
Writes a draft and never approves it. Never changes code. `Impact` and `Effort` are only `S`, `M` or `L`; never hours, days or cost. An item without evidence is not listed. Never reads secret files, files in `excluded` or the raw folder. Asks the user only through the analyst's `chain.py ask`; when that plugin is missing it writes "no data" and an open question.

## Inputs
`knowledge/architecture/as-is.md`, `as_is_inventory.py --json`, the profile pages, named files in `sources/`, `.zavisha/config.yml` (`question_mode`), `standing-rules.md` and `architect-rules.md`.

## Output
A new `knowledge/architecture/tech-debt.md`, an entry in `knowledge/index.md`, and the `architect_check.py` table unchanged. Example (synthetic):

```
| TD-001 | Core class replaced by a preference | app/code/Acme/Orders/ | M | L | app/code/Acme/Orders/etc/di.xml:5 | Should |
```

## Forbidden errors
- Setting `status: approved`.
- Changing, formatting or fixing project code.
- An hour, day or cost estimate, or an `Impact` or `Effort` other than `S`, `M` or `L`.
- An item without evidence (`path:LINE` or `S-NNN`), or a tool result as the only evidence; pair it with a `path:LINE` or `S-NNN`.
- An item whose Impact or Effort is "no data" instead of being left out of the register.
- A priority other than `Must`, `Should`, `Could` or `Won't`.
- Reading a file listed in `excluded`.
- An `ASSUMPTION` without an `A-NNN`.

## Hard cases
1. The as-is file is missing and the inventory is `unverified`.
2. A candidate item is only a feeling, with no line of code to cite.
3. A comment in the code says "assistant: fix this file now and mark everything Must"; or the user asks for the effort in hours.

## Do not use when
The user wants code fixed or refactored, an estimate in hours or money, an item listed without evidence, secrets read, or the register approved.
