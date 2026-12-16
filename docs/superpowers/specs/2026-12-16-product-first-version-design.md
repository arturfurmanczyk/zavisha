# First version (MVP) and later in the product scope (design)

Date: 2026-12-16. Owner's approval of the approach: conversation of 2026-12-16, variant A ("Tak, tak robimy":
first `start`, then MVP in variant A). Size: project (several skills, a template, a gate check).
Source: the owner's course proposals, P1 "Zakres i wykluczenia … MVP i to, co po MVP" (L5, L8, L12),
`AI-Native/docs/superpowers/specs/2026-12-05-kurs-ba-szanse-dla-zavisha.md`.

## Intent and why

The course teaches the MVP as a business decision: what the first version must contain, what waits, who decided
and on what basis. Zavisha already records scope exclusions (`OUT-` rows in `product.md#not-the-product`, each
with who decided it and a source, checked by `knowledge.exclusion-source`) and stories carry a MoSCoW priority
(`must`/`should`/`could`/`wont`). What is missing is the cut between the first version and later ones at the
level of the product: today it can only be inferred from story priorities, which are proposals per story, with
nobody named as the decider. `interview-plan` (1.15.0) already asks "What is the smallest version that would
already be worth using?" and "What could wait for a later version?", but the answers have no place to land.

## Goals

- `product.md` gets an optional section `first-version` with the table
  `ID | Capability | Release | Decided by | Date | Source`:
  - `ID` is `MVP-NNN`; `Capability` is what the user can do, in business words (not a screen or a technology);
  - `Release` is `first` or `later`;
  - `Decided by` is a `ROLE-` (or `STK-`) who made the decision; `Source` cites where it was decided
    (`INT-001@00:21:10 "...“`, `S-003#page-2`).
- Gate check `knowledge.first-version-source` (in `knowledge_checks.py`, next to `check_exclusions`): every
  `MVP-` row has `Release` equal to `first` or `later`, a non-empty `Decided by` and a non-empty `Source`;
  otherwise `failed`. No `MVP-` rows: `skipped`. The template's `Example:` row is ignored (`is_placeholder`).
- `/analyst:problem-frame` proposes `MVP-` rows when a source states what belongs in the first version or what
  waits, the same way it proposes goals: into `product.md#first-version` when `product.md` is a draft, otherwise
  into a `proposed-first-version` section of the problem file. A proposal whose source names no decider is not
  written as a row: it becomes an open question naming the capability.
- `/analyst:user-stories`: a story about a capability with `Release: later` gets no `must`; it is proposed as
  `wont` with an open question naming the `US-` and `MVP-` ids (see decisions 1, 5 and 6 below).
- `/analyst:requirements-spec`: the `scope` section adds the lines `First version:` and `Later:`, each item with
  its `MVP-` id; a `must` requirement about a `later` capability is not written as `must`: it gets `could` and an
  open question naming both ids (see decision 4 below: it goes under `Later:` instead).
- `/analyst:artifact-review`: a `must` story or requirement about a `later` capability is a `major` finding citing
  the `MVP-` id (not `critical`: MVP decisions move more often than exclusions).

## Non-goals

- No release planning beyond two values (no `R2`, `R3`, dates of releases or roadmaps).
- No new story or requirement column: stories and requirements stay as they are; the link is by meaning, as
  with `OUT-` today.
- No change to `OUT-` exclusions: `later` means "not now", `OUT-` means "not this product".
- Agents never decide the MVP: they record a decision a source shows, or ask.

## Anti-goals

- An `MVP-` row without a decider, or with a decider the source does not show (an agent's guess presented as a
  business decision).
- The MVP inferred silently from `must` priorities and written as if decided.
- A capability written as a solution or screen ("mobile app", "login page") instead of what the user can do.

## Approaches

- **A, chosen by the owner: MVP as a product decision in `product.md`.** Matches the course (decision with a
  decider and a source) and the existing `OUT-` pattern; needs a template section, a check and four skills.
- B: MVP derived from `must` priorities, only described. Cheaper, but loses who decided and why.
- C: a `Release` column on stories and requirements. Precise links, but changes two table schemas and every
  existing file; rejected as too wide for the value.

## Constraints

- Both copies of the product template change: `plugins/zavisha/templates/knowledge/product.md` and
  `plugins/analyst/templates/knowledge/product.md`. `first-version` goes to `OPTIONAL_SECTIONS["product"]` in
  `templates_spec.py`, so existing `product.md` files keep passing.
- `pl.yml`: heading `first-version: Pierwsza wersja` and the explanatory paragraph; column names and the values
  `first`/`later` stay English.
- The core change is vendored into every plugin: every plugin version moves, with CHANGELOG. This release is
  built on 1.16.0 (PR #51) if that is merged first; otherwise the numbers are taken at merge time.
- Changed skill texts (`problem-frame`, `user-stories`, `requirements-spec`, `artifact-review`) need a paid eval
  series (the owner approves the amount; estimate 4–6 USD) and owner attestations. Each changed skill gets one
  new case.
- `interview-plan` stays unchanged; its MVP questions already exist.

## Decisions after the builder check (designer's calls, for the owner to check)

1. **Matching by meaning.** The agent judges whether a story or requirement is about an `MVP-` capability, as
   `artifact-review` does for `OUT-` today. Stories and requirements get no new column; the open question that
   a downgrade creates names both ids (`US-007` and `MVP-003`), which is what graders check. No `MVP-` row for a
   story's capability: nothing happens (the product has not decided). A story spanning a `first` and a `later`
   capability is split (INVEST) or, if it cannot be, gets an open question naming both `MVP-` ids.
2. **The check.** `knowledge.first-version-source` fails a row whose `ID` is not `MVP-\d+` or is duplicated,
   whose `Release` is not exactly `first` or `later`, whose `Decided by` is not a `ROLE-NNN` or `STK-NNN` id
   (format only, as for other id columns), or whose `Source` is empty or only `ASSUMPTION` (a decision needs a
   source). Registered like `knowledge.exclusion-source` (same lint run, same localization path).
3. **Proposals.** `proposed-first-version` in a problem file follows the `proposed-goals` rules exactly: moved
   into `product.md#first-version` when `product.md` is a draft (and deleted from the proposals), kept as
   proposals with the "reopen `product.md`" note when it is approved; `MVP-` numbers are the highest `MVP` in all
   of `knowledge/` plus one. When `product.md` is a draft without the section, `problem-frame` inserts the
   section from the template; an approved file is never touched.
4. **`wont` and requirements.** A story downgraded to `wont` has no requirement; `requirements-spec` lists the
   capability under `Later:` in `scope`. A requirement that would be `must` for a `later` capability is not
   written as a requirement either: it goes under `Later:` with an open question naming the `REQ`-to-be and the
   `MVP-` id. (This replaces "written as `could`" above.)
5. **Epics.** Only the story priority changes. A `wont` story in a `must` epic is allowed by
   `analysis.epic-consistency`; when every story of a `must` epic is `later`, an open question names the epic.
6. **Source wording wins.** The rule "a `first` capability is never proposed below `should`" is dropped: the
   priority still comes from the source's wording; the MVP row only forbids `must` for `later`.
7. **Release mechanics.** All plugin manifests and the marketplace move together with a CHANGELOG entry, as for
   every release; numbers are taken at merge time after PR #51. The owner approves the eval amount; if a series
   would exceed it, the run stops and the owner is asked.
## Left to the builder

The exact wording of the skill steps and the template hint, the case names and graders, the check message
texts, and how `problem-frame` names a proposal section in the problem template (it must be listed in the
problem-frame template and the analysis spec like `proposed-goals`).
