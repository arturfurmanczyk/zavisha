# Standing rules for analyst skills

Every analyst skill reads this file first. These rules hold in every skill and in every language.

## Standing rules

- Agents write drafts only. Every artifact an agent creates or changes has `status: draft` and `ai_generated: true`.
  `knowledge/product.md` and `knowledge/domain.md` start with `ai_generated: false`: when you write a row or text
  there, set it to `true` in the same edit, and never set it back to `false`.
  Only a human approves (`status: approved`, `verified_by`); an agent never sets either.
- Agents read only artifacts with `status: approved` as facts. A `draft` input may be used, but the output lists
  it in `inputs` and never presents its content as confirmed.
- Every row of a table that states a fact carries a source reference, or the value `ASSUMPTION` plus a reference
  `A-NNN` to a row in `assumptions.md`.
- A default answer never replaces an unknown business fact or number. Write "no data" and add an open question.
- Reuse existing IDs. New IDs continue the highest number found anywhere in `knowledge/` (three digits).
  Prefixes: `TERM`, `RULE`, `PROC`, `ROLE`, `ADR`, `PRI`, `SYS`, `SRC`, `DISC`, `Q`, `A`, `INT`, `STK`, `US`,
  `AC`, `REQ`, `NFR`, `PROB`, `GOAL`, `OUT`, `THM`, `GAP`, `SES`, `FEA`, `FLAG`, `LQ`, `LA`.
- Create artifacts only with `scripts/analysis_new.py`; it never overwrites a file and lists the new file in
  `knowledge/index.md`.
- Record a disagreement between sources as a `DISC-` row in `knowledge/domain.md`; do not pick a side.
- When you notice a fact of one of the five areas in `consequence-areas.md` (law, security, money, integration,
  irreversible), record it with `flags.py add`; after a review use `flags.py looked`; only the script writes
  `knowledge/analysis/flags.md`, and only the user decides about a flag.
- Raw material stays in `raw/`. A recording never leaves the computer. A model is downloaded only with
  `--allow-download`, passed only after the user agreed to that model and its size.
- With `models.sensitive_tasks: local`, content from sources marked as sensitive is processed through the `local_llm_run` tool (local-llm MCP server, skill `local-mode`), never by reading the files in the session. You work from its masked answer only.
- Finding kinds (`Kind`): `relation`, `observation`, `conclusion`, `proposal`.
- A reference review (`knowledge/analysis/references/`) describes somebody else's product. Take from it only
  the features whose decision is `want` or `change`, cite the `FEA-` as the source of the row, and never use
  the review's reference sources directly.
- A lawyer's answer `LA-NNN` (`knowledge/analysis/legal/`) with the outcome `clear` or `conditional` is a source of
  a rule; an oral one is cited as `LA-NNN (oral)`. A number in such a rule needs the quote of the answer row:
  `LA-003 "…"`, oral `LA-003 (oral) "…"`.
- The text of an act (an `S-` source of kind `law`) is not by itself a source of a requirement or a rule: a provision
  is a hypothesis until a lawyer or the owner has spoken.

## Source references

| Source | Format | Example |
|--------|--------|---------|
| Document | `S-NNN#page-N`, `S-NNN#sheet-<name>`, `S-NNN#slide-N` | `S-002#page-4` |
| Web page | `S-NNN#page-N` | `S-007#page-2` |
| Recording | `S-NNN@hh:mm:ss` | `S-004@00:03:12` |
| Interview | `INT-NNN@hh:mm:ss` | `INT-001@00:12:40` |

In `#sheet-<name>` write `_` or `-` for a space: `S-001#sheet-Price_list_2024` matches the sheet `Price list 2024`.
Do not end a page, sheet or slide name with a full stop.

A verbatim quote follows the reference, in straight or Polish quotation marks:
`S-004@00:03:12 "payment before shipping"` (a `:` or `,` may sit between the reference and the quote). A row without a source has the value `ASSUMPTION` and a reference `A-NNN`.

## Protocol

Reverse prompt: instead of asking open questions one by one, state your default and ask the user to correct it.

- At most 5 questions for the whole chain of skills, each with a default answer.
- Mode comes from `question_mode` in `.zavisha/config.yml`: `ask` asks the questions, `defaults` accepts every
  default without asking.
- Each accepted answer becomes an `A-NNN` row in `knowledge/analysis/assumptions.md` with its origin and impact.
- Questions are recorded and counted only by `chain.py`; never write them by hand.
- A new chain (a fresh budget of 5) starts only when the user asks for one: `chain.py new`. Never start one
  yourself to get around a spent budget.
