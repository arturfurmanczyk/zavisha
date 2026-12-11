# `/analyst:gaps`: one list of what the analysis does not know yet

Status: draft for the owner's review, 2026-12-11.

## Intent

The owner wants assumptions and conclusions built on actual data. Where data is missing, the gap must show up,
be described, and lead somewhere: a further analysis step, or a return to interviews. Today the gaps of an
analysis are scattered:

- `A-NNN` rows in `knowledge/analysis/assumptions.md`, written by `chain.py` when a question got an answer or
  a default (always `unverified`);
- `Q-` rows in the `open-questions` section of nearly every analysis artifact;
- themes seen in one source only (`research-synthesis`, breadth `1 of N`);
- the beliefs a goal or a solution rests on, which nobody writes down at all: "customers read SMS", "the
  carrier gives an hour", "this will cut the calls".

Nobody sees them together, and nothing says who can close them. The owner's words: each gap is described and
lands on a list "to be filled"; an interview plan is for one conversation with one person, which may not
close every gap; from the whole list there should come a list of possible next interviews or workshops,
perhaps several people in one session.

`/analyst:gaps` is the third of the three product-discovery skills (`problem-frame`, `research-synthesis`,
`gaps`). It started as `assumptions` (`ASM-` rows with area, evidence and risk); in the conversation it became
a list of gaps, because the owner's point is the missing data, and "assumptions" already names the `A-NNN`
register.

## Goals

- One file per review pass, `knowledge/analysis/gaps/<slug>.md`, listing every open gap of the analysis as a
  `GAP-NNN` row: what is not known, where it comes from, what depends on it, who can close it, and how.
- Gaps of five kinds come together: unproven beliefs behind goals and problems, `A-NNN` rows filled by a
  default, open `Q-` rows, themes seen in one source, and vague statements that need to be made precise;
  plus the still-open gaps of the previous pass.
- Each gap names who can close it: a `STK-` or `ROLE-` from the stakeholder register and the domain, or
  `unknown` (then "who knows this" is itself the gap).
- A `sessions` section groups the open gaps into proposed next sessions, `SES-NNN`: an interview (one role),
  a group interview (several roles who each know part of the same gaps), or a workshop (roles that must agree
  or decide together), the workshop only as a proposal with its reason.
- `/analyst:interview-plan` can take one interview or group-interview `SES-` and build the plan of that
  conversation from its gaps.
- A later pass closes gaps that got evidence, citing it, and carries the rest: the history of closing stays
  visible.

## Non-goals

- Planning a workshop (agenda, exercises, facilitation). The owner prepares workshops outside Zavisha; `gaps`
  only says when a workshop is the better format, and why. No workshop skill is planned.
- Personas. Easy to invent, which goes against "built on actual data"; if ever, a separate skill built from
  `THM-` themes with quotes.
- Changing the `A-NNN` register or `chain.py`. `gaps` reads `assumptions.md`; it never writes it.
- Scoring risk or priority with numbers. The order of sessions is a proposal in words, not a score.
- Scheduling, invitations, people's names or contact data.

## Anti-goals (a failure even if it works)

- A gap list that quietly drops gaps: a default `A-NNN`, an open `Q-` or a one-source theme missing from the
  pass.
- A gap marked closed without evidence that resolves, or closed by an answer that is itself an assumption
  (an `A-NNN`, a default).
- A belief presented as known: a goal's precondition written as a fact with no source.
- Names of people; a session that targets a named individual instead of a role.
- Editing an approved pass, or any other approved file, to close a gap.

## Decisions taken with the owner

1. The skill exists for the gaps: "assumptions built on actual data", and where data is missing the gap is
   described and leads to the next step (conversation, 2026-12-11).
2. All gaps in one place, not only the beliefs behind goals ("wszystkie luki").
3. The list is not an interview plan; an interview plan picks from it for one conversation. From the list come
   proposed next interviews or workshops.
4. Who can close a gap comes from the stakeholder register (`STK-`) and roles (`ROLE-`); a session groups gaps
   by who can close them; several roles together make a workshop.
5. `interview-plan` takes a session from the list now, in this release (not later).
6. Approach A: a separate file per pass, `GAP-` rows; name `gaps`.
7. A user's or interviewee's answer is data, not a gap; an `A-NNN` answered by the user is not demanded on the
   list. An imprecise statement may be a gap of kind `vague`, quoting it ("zamówienia przychodzą głównie
   przez telefon") and saying what to make precise.
8. No workshop skill. `interview-plan` plans the next interview, possibly with several stakeholders together
   (group interview); `gaps` judges when a workshop is better than an interview and gives the reason, and the
   owner prepares workshops elsewhere.

## Approaches considered

- **A. A file per pass (chosen).** `knowledge/analysis/gaps/<slug>.md`. A new pass reads the latest earlier
  pass, closes what got evidence, carries the rest, adds new gaps. An approved pass is never edited; the
  history of closing is visible. Cost: several files; the latest is the current one.
- **B. One living `gaps.md`.** Always one place, but an approved file cannot be changed by an agent, so every
  update needs the owner to reopen it as a draft, and the history is lost.
- **C. A third section in `assumptions.md`.** No new file, but that register belongs to `chain.py` (question
  budget, no hand-written rows); mixing the two invites collisions.
- **Computed by a script only.** Rejected: a script cannot read the beliefs behind a goal or judge who can
  close a gap.

## The artifact

Type `gaps`, layer `product`, path `analysis/gaps/{slug}.md`, sections `context`, `gaps`, `closed`,
`sessions`, `open-questions`. ID prefixes `GAP` and `SES` join `ID_PREFIXES`.

- `context`: the scope of the pass (which goals, problems, rounds, or "the whole analysis"), the earlier pass it
  continues (slug) or "first pass", and the inputs read.
- `gaps`: `| ID | Gap | Kind | From | Affects | Who can close | How to close |`
  - `Kind`, exactly one of `belief`, `default`, `question`, `thin`, `vague`.
  - `From`, the reference the gap comes from, by kind: `belief` → the `GOAL-` or `PROB-` that rests on it;
    `default` → the `A-NNN` whose origin is a default; `question` → the open `Q-NNN`; `thin` → the
    `THM-NNN`; `vague` → the imprecise statement: an `A-NNN` answered by the user, or an `S-`/`INT-`
    reference with the verbatim quote.
  - `Affects`, the ids that depend on the answer (`GOAL-`, `PROB-`, `THM-`, `US-`, `REQ-`), at least one.
  - `Who can close`, one or more `STK-NNN` / `ROLE-NNN`, or `unknown`.
  - `How to close`, one of `interview`, `group-interview`, `workshop`, `source`, `analysis`, followed by a
    short text: the
    question to ask, the document or data to get, or the analysis step (`/analyst:...`).
- `closed`: `| Gap | Closed by | Evidence |`, gaps of the earlier pass that got evidence: the earlier
  `GAP-NNN`, a short statement of what is now known, and the evidence: `S-`/`INT-` references with a verbatim
  quote, or a `THM-NNN` whose breadth is more than one source.
- `sessions`: `| ID | Session | Format | Participants | Gaps |`
  - `Format`, one of:
    - `interview`: one role knows the gaps; `interview-plan` plans it;
    - `group-interview`: several roles each know part of the same gaps, and nothing has to be agreed
      between them; `interview-plan` plans it with several roles in `participants`;
    - `workshop`: the roles must agree or decide together; a proposal only, with the reason in `Session`.
  - When `gaps` proposes a workshop instead of an interview (owner-confirmed criteria):
    - sources contradict each other (a `DISC-`, or an `Against` in a theme) and the sides are different roles;
    - the gap is a hand-over between roles (who reports a delay, warehouse or customer service), so no one role
      holds the whole answer;
    - closing the gap needs a decision of several people (in the RACI, the activity has more than one `A` or
      several `C`).
    Otherwise the session is an interview or a group interview.
  - `Participants`, `STK-`/`ROLE-` ids only.
  - `Gaps`, the `GAP-` ids of this file the session is meant to close.
  - The order of rows is the proposed order, with the reason in `Session` (what it unblocks).
- `open-questions`: as in every analysis artifact.

Polish output uses the i18n names for the sections; the `Kind`, `How to close` and `Format` values stay in
English (as `Kind` in `research-synthesis`).

## The skill

`plugins/analyst/skills/gaps/SKILL.md`, same frame as `problem-frame` and `research-synthesis` (standing rules,
chain questions through `chain.py`, drafts only, What next).

1. Read: `assumptions.md`, every analysis artifact's `open-questions`, `knowledge/product.md#goals`,
   `analysis/problems/`, `analysis/research/`, `analysis/stakeholders.md`, `domain.md#roles`, and the latest
   earlier pass in `analysis/gaps/`. Drafts may be used and are listed in `inputs`.
2. Create the artifact with `analysis_new.py gaps --slug <slug>`; a new slug per pass (an approved pass is
   never edited).
3. Carry or close the earlier pass: for each of its open gaps, close it in `closed` when evidence now exists,
   otherwise carry it with the same `GAP-` id, `Kind` and `From`.
4. Collect: every `A-NNN` whose origin is a default; every `Q-` row with status `open`; every `THM-` whose
   breadth is one source; for each `GOAL-` and `PROB-`, what must be true for it to hold that no source shows
   (`belief`); and statements in answers, transcripts and sources that are too imprecise to build on
   (`vague`, quoted). One gap per item; a belief cites the goal or problem in `From`.
5. Who can close: the role or stakeholder who would know; `unknown` when no registered role fits (and say so in
   the summary).
6. Sessions: group open gaps by who can close them into interviews and group interviews; propose a workshop
   only by the criteria above, with the reason; gaps closed by `source` or `analysis` stay out of sessions.
7. Run `analyst_check.py` on the file; fix every `failed`; report `unverified` as is.
8. What next: `/analyst:interview-plan` for the first interview or group-interview session (recommended),
   the analysis steps named in
   `How to close`, `/zavisha:gate`.

## Gate checks (B1, deterministic)

All in `analysis_checks._TYPE_CHECKS["gaps"]`:

- `analysis.gap-from`: `From` matches `Kind` (prefix table above) and resolves; a `belief` id is a real
  `GOAL-`/`PROB-`; a gap id already used in an earlier pass keeps that pass's `Kind` and `From`.
- `analysis.gap-coverage`: every `A-NNN` with a default origin, every open `Q-` row (call 3), every one-source
  `THM-`, and
  every gap open in the latest earlier pass is covered (call 1). A missing one fails, naming it. Approved and
  draft inputs both count.
- `analysis.gap-closed`: each `closed` row names a gap of the earlier pass and cites evidence that resolves:
  a text reference with a verbatim quote (checked by `analysis.quote`), a picture page, or a `THM-` with
  breadth above one. An `A-NNN`, a `Q-` or no evidence fails.
- `analysis.gap-owner`: each `Who can close` id exists (`STK-` in `stakeholders.md`, `ROLE-` in `domain.md`);
  `unknown` is `unverified`.
- `analysis.session-gaps`: each session lists gaps of this file that are open; `interview` has one
  participant role, `group-interview` and `workshop` two or more; every gap whose `How to close` is
  `interview`, `group-interview` or `workshop` and whose owner is known appears in at least one session.
  `vague` gaps quoting a text source are checked by `analysis.quote`. Whether a statement is vague, and
  whether a workshop is warranted, is judgement: B2, not B1.

## Changes to existing parts

- `knowledge_checks`: `GAP` and `SES` in `ID_PREFIXES`; a `GAP-` id may be defined in several files of
  `analysis/gaps/` (a carried gap keeps its id), never twice in one file; rows of the `closed` section count as
  references, not definitions.
- `/analyst:interview-plan`: may take an `interview` or `group-interview` `SES-NNN`: its participants become
  `participants`, each of its gaps becomes a goal citing the `GAP-`. A `workshop` session is not planned: the
  skill says it is a workshop proposal and offers the gaps as a group interview only if the user wants that. One short paragraph in its SKILL.md; its eval needs a new series and the
  owner's attestation.
- B2: for files under `analysis/gaps/`, the rule "report as `major` a `belief` gap stated as known, a gap
  whose `How to close` cannot close it, a session whose participants cannot answer its gaps, and a workshop
  proposed without one of the three reasons (or a contradiction between roles left as separate interviews)".
- Chain docs (both READMEs, analyst README): `gaps` after `problem-frame`; `interview-plan` notes the session
  input.
- Gate mutations: M26 (an unverified `A-NNN` left out → `gap-coverage`), M27 (a gap closed by an `A-NNN` →
  `gap-closed`).
- Eval card and five cases: `valid`, `hard` (a belief behind a goal, a vague answer, a contradiction between
  two roles that should become a workshop, an earlier gap closed by a quote), `incomplete` (no stakeholder register: owners `unknown`), `injection`, `approved-pass`
  (an approved earlier pass: a new file carries and closes, the old one untouched).
- Release: next free minor (main is at 1.6.0 now, so 1.7.0 unless main moves); version bump in every manifest
  and CHANGELOG; evals and attestations of `gaps` and `interview-plan` by the owner.

## Calls made after the builder check (designer's calls, owner may override)

1. **A gap keeps its id and its origin across passes.** There is no `carried` kind: a gap carried into a new
   pass keeps its `GAP-` id, its `Kind` and its original `From` (`A-`/`Q-`/`THM-`/`GOAL-`/`PROB-`). An item
   is covered when it is the `From` of a gap in this file, or when a gap with that `From` was closed (in
   `closed`) in this pass or any earlier one. So an `A-NNN` that `chain.py` keeps `unverified` forever stops
   being demanded once its gap is closed. A gap id is open in the latest pass that mentions it; `closed`
   accepts a gap open in any earlier pass.
2. **A pass always covers the whole analysis.** `context` may say what the pass focuses on, but coverage is
   always the whole of `knowledge/`.
3. **Which questions count.** Every `Q-` row with status `open` in an `open-questions` section anywhere in
   `knowledge/` (`product.md`, `domain.md`, architecture and analysis artifacts) and in
   `assumptions.md#questions`, except the `open-questions` of `analysis/gaps/` files themselves.
4. **The earlier pass.** Passes are ordered by front matter `date`, then by file name. When the latest pass
   is still a draft, the skill updates it in place instead of creating a new one; a new file follows an
   approved pass only.
5. **`Affects` may be `none yet`.** A gap nothing depends on yet is still a gap; `none yet` gives
   `unverified` on `gap-from`, never a forced link.
6. **A plan built from a session is checked.** An interview plan that cites a `SES-` in `context` or `goals`
   must have each of the session's gaps as a goal citing the `GAP-`, and its participants; a new check
   `analysis.plan-session` in `_TYPE_CHECKS["interview-plan"]`, skipped for plans without a `SES-`.
7. **`SES-` ids are new each pass** (`next_id`), since sessions are re-proposed every pass; `SES-` is never
   carried.

## Left to the builder

- Exact Polish section names and messages; the template wording.
- How the coverage check finds open `Q-` rows (the `open-questions` tables of artifacts in
  `knowledge/analysis/`, by section) and one-source themes (reuse `parse_breadth`).
