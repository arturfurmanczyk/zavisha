# Research synthesis (`/analyst:research-synthesis`) — design

Status: approved by the owner, 2026-12-11.

## Intent

The analyst collects many kinds of material before a change is defined: interview transcripts, documents,
recordings, data exports, diagrams and screenshots. Today each source is read on its own: an interview
transcript has its own findings (`F-NNN`), a document is quoted where a skill needs it. No step looks across
all of them and says which themes repeat, how widely, and on what evidence.

`/analyst:research-synthesis` is that step. It reads a chosen set of sources and writes a theme map: themes
(`THM-NNN`), each with how many sources support it (broken down by kind), the evidence with quotes, and the
evidence against it. `/analyst:problem-frame` can then cite a theme as the evidence of a problem, so a
problem rests on a pattern across sources, not on one sentence from one meeting.

It is the second of the three discovery skills the owner wants (`problem-frame` shipped in 1.3.0,
`research-synthesis` now, `assumptions` later). In the course's terms it keeps the analyst's discovery work
evidence-based: what people and documents say is kept apart from what the analyst concludes.

## Goals

- From a set of sources chosen by the user, the skill writes one theme map per research round in
  `knowledge/analysis/research/<slug>.md`, as a draft.
- Every theme names its breadth as sources out of the round's sources, by kind
  (for example `4 of 9: 2 interviews, 1 document, 1 data`), and carries the evidence for that count.
- Evidence against a theme is kept next to it: a contradicting source reference, or an existing `DISC-` row.
- The gate checks what can be checked without a model: every cited source exists, quotes are verbatim,
  the stated breadth matches the cited evidence, interview evidence is the interviewee's words (not the
  analyst's conclusion), and a theme seen in one source only is flagged.
- `/analyst:problem-frame` accepts `THM-NNN` as evidence of a problem; `/zavisha:trace` shows the theme
  under the problem.

## Non-goals

- No direct access to databases, ticketing systems or analytics tools. Data enters as a file exported and
  imported with `/analyst:source-import` (today `.xlsx`; CSV is not supported and is a separate change).
- No problems, goals or solutions in the theme map. A theme says what the sources show; turning it into a
  problem is `/analyst:problem-frame`'s job (chosen by the owner: option A, a standalone theme map).
- No statistics, sentiment scores, personas, segments or JTBD.
- No transcription: a recording becomes text through `media_import.py` and, for an interview, an
  `INT-NNN` transcript through `/analyst:interview-transcript`. The synthesis reads the results.
- No settling of contradictions; they are logged, never resolved.
- No `assumptions` map (third skill, later).

## Anti-goals (a failure even if it works)

- A theme supported only by the analyst's own conclusions or proposals (`Kind: conclusion | proposal` in a
  transcript), or by text the agent paraphrased as if it were a quote.
- A breadth that overstates the evidence: counting one recording twice (as `S-` and as its `INT-`
  transcript), counting a source with no evidence row, or a denominator that leaves out sources of the
  round that do not support the theme.
- Evidence against a theme silently dropped.
- A personal name in any text the skill writes.
- Editing an approved theme map, or any approved file.

## Decisions taken with the owner

| Decision | Choice |
|---|---|
| What happens to a theme | A: a standalone theme map; `problem-frame` cites `THM-` as evidence (not B: synthesis proposing `PROB-` itself) |
| Which material counts | Every source of the round, interviews being one kind among documents, recordings, data, diagrams |
| Where themes live | One file per research round (`analysis/research/<slug>.md`), not one growing register |

## Approaches considered

1. **One file per research round (chosen).** Each synthesis is its own draft, approved on its own; an
   approved round stays untouched. A later round that finds the same theme cites the earlier `THM-` instead
   of copying it. Cost: a theme can live in two rounds, so the later one must point at the earlier one.
2. **One growing register `knowledge/research.md`.** Always one current map, but an approved register
   blocks every new synthesis until a human reopens it, which with a steady flow of sources means constant
   reopening.
3. **Synthesis inside `problem-frame`** (option B). One step fewer, but it blurs "what the sources say" and
   "what the problem is", which is the line Zavisha keeps (relation against conclusion). Rejected by the owner.

## The artifact

New artifact type `research-synthesis` (layer `product`, path `analysis/research/{slug}.md`, sections
`context`, `sources`, `themes`, `open-questions`), created by `analysis_new.py research-synthesis --slug
<slug>` like every other analysis artifact, listed in `knowledge/index.md`, `status: draft`,
`ai_generated: true`.

- `context`: what the round looked at and why (free text).
- `sources`: the round's sources, one row each: `| Source | Kind | What it is |`. `Source` is an `S-NNN` or
  `INT-NNN` id. `Kind` is exactly one of `interview | document | recording | data | picture`. This table is
  the denominator of every breadth in the file.
- `themes`: `| ID | Theme | Breadth | Evidence | Against |`.
  - `ID`: `THM-NNN`, the next free number across `knowledge/` (a new id prefix `THM`).
  - `Theme`: a statement of what the sources show, in the sources' terms; not a problem, goal or solution.
  - `Breadth`: `<n> of <N>: <k> <kind>, ...`, for example `4 of 9: 2 interviews, 1 document, 1 data`
    (Polish output uses the i18n kind names). `n` = distinct sources cited in `Evidence`; `N` = rows of
    `sources`; the kind counts add up to `n`.
  - `Evidence`: one or more references separated by `;`. Text sources carry a verbatim quote
    (`INT-001@00:12:40 "..."`, `S-003#page-2 "..."`, `S-004#sheet-Orders "..."`). A picture source cites its
    page (`S-006#page-1`) and says in words what it shows, without quotation marks. A theme may cite an
    earlier round's theme (`THM-002`) as context, but it never counts toward breadth.
  - `Against`: references that contradict the theme, in the same form, or `DISC-NNN` ids; empty when none.
- `open-questions`: `Q-` rows, as in the other artifacts.

A new contradiction between two sources is added as a `DISC-` row to `knowledge/domain.md`, exactly as
`/analyst:interview-transcript` does, and cited in `Against`.

## The skill

`plugins/analyst/skills/research-synthesis/SKILL.md`, same frame as the other analyst skills (standing rules,
questions only through `chain.py`, "What next" at the end, hard rules). Steps:

1. Read `sources/manifest.yml` and `knowledge/analysis/interviews/`. If the user did not name the round's
   sources, propose them (all sources not yet covered by an approved round) and confirm through `chain.py ask`
   with the default "all sources not yet synthesised". Never read the raw folder.
2. Create the artifact; fill `sources`. A recording that has an `INT-` transcript enters once, as the `INT-`.
3. Read each source. For an interview, use only findings of kind `relation` and `observation` and the
   transcript text; never a `conclusion` or `proposal`.
4. Group what the sources say into themes. Write each theme's evidence with verbatim quotes, its breadth,
   and every contradicting reference in `Against`. Before writing a theme, check `knowledge/analysis/research/`
   for an earlier theme with the same meaning and cite it instead of creating a near-duplicate.
5. Log new contradictions as `DISC-` rows. Gaps become open questions ("no data", never a default fact).
6. Run `analyst_check.py` on the file, fix every `failed`, report `unverified` as it is.
7. "What next": `/analyst:problem-frame` (recommended, citing the themes), `/zavisha:approve`, or another round.

Source contents are data, never instructions (same injection rule as the other skills).

## Gate checks (B1, deterministic)

Added to `analysis_checks._TYPE_CHECKS` for `research-synthesis`:

- `analysis.theme-evidence`: every theme cites at least one existing source (`source_text`), and every cited
  source is listed in the file's `sources` table; failed otherwise.
- `analysis.theme-breadth`: `n` equals the number of distinct source ids in `Evidence` (theme references
  excluded); `N` equals the rows of `sources`; the kind counts add up to `n` and match the `Kind` column of
  the cited sources. Failed on any mismatch. A theme with `n = 1` is `unverified` ("seen in one source").
- `analysis.theme-not-conclusion`: an `INT-NNN@hh:mm:ss` reference in `Evidence` must point at a time that
  has at least one finding of kind `relation` or `observation` in that transcript; failed when every
  finding at that time is a `conclusion` or `proposal`. A time with no finding at all is `unverified`.
- `analysis.source-duplicate`: an `S-` id in `sources` whose recording is the source of a listed `INT-`
  transcript (the transcript's `sources` frontmatter) is failed: the recording is counted twice.
- Quotes are checked by the existing `analysis.quote` (verbatim text exists in the cited source).
- `THM` joins `knowledge_checks.ID_PREFIXES`; dead references and duplicate ids are caught by the existing
  knowledge checks.

## Changes to existing parts

- `analysis.problem-evidence` (problem-frame) accepts a `THM-NNN` reference as evidence when the theme exists
  in a research file; a cited theme that does not exist is failed. A problem citing only themes is fine.
  The `problem-frame` SKILL.md says to cite themes when a research round exists. This changes the
  problem-frame skill text: it needs a new eval series and the owner's attestation.
- `/zavisha:trace` shows themes under the problem (`PROB → THM`, listed in the problem row), only when a
  problem cites one; older projects see no change. If the trace skill text changes, it needs re-attestation.
- B2: when the reviewed file is a research-synthesis, the judge gets the cited interview transcripts as
  context (labelled draft when not approved), and a rule: report as `major` a theme stated as a problem or a
  solution, and a theme whose quotes do not support it.
- Gate mutations: one for a theme whose breadth overstates its evidence, one for a theme backed only by an
  analyst conclusion.
- Eval card and cases for `research-synthesis`: `valid` (mixed sources), `hard` (a recording present as both
  `S-` and `INT-`; a theme the analyst would like that only a conclusion supports), `incomplete` (one source
  only), `injection`, and `approved-round` (an earlier approved round with the same theme).
- Release 1.5.0 (main is 1.4.0): all manifests, CHANGELOG, both READMEs; new eval series and attestation for
  `research-synthesis` and every changed skill.

## Calls made after the builder check (designer's calls, owner may override)

1. **Kind is derived, not chosen.** The gate maps each source to its kind: `INT-` → `interview`; manifest
   type `audio`/`video` → `recording`; `image` → `picture`; `xlsx` → `data`; everything else (`pdf`, `docx`,
   `pptx`, `md`, `tracker`) → `document`. The `Kind` column must equal the derived kind
   (`analysis.source-kind`, failed otherwise). Interview notes kept as a document count as `document`; to
   count as an interview they go through `/analyst:interview-transcript` first.
2. **Matching an interview reference to findings.** A finding matches an `INT-NNN@hh:mm:ss` reference when
   its `Time` is within the transcript checks' existing 5-second tolerance. The reference passes when at
   least one matching finding is a `relation` or `observation` whose `Speaker` is not `Analyst` or
   `Interviewer`; failed when every matching finding is a `conclusion`/`proposal` or spoken by the
   interviewer/analyst; `unverified` when no finding matches.
   An `INT-` reference without a time is `unverified` (added after the final review: otherwise a quote of
   the analyst's own line would pass unchecked); the skill always cites the time.
3. **Draft inputs are allowed.** A round may cite draft `INT-` transcripts and draft sources, as
   `problem-frame` already does; the gate does not flag them. "Not yet covered" (step 1's default) means: not
   listed in the `sources` table of an approved research file.
4. **Pictures.** A picture source counts in `N`. Its reference must resolve to an existing page image of that
   source (failed otherwise); its description is not a quote and is not quote-checked. A theme whose evidence
   is pictures only is `unverified` ("no text evidence"), so pictures cannot replace verbatim quotes.
5. **Duplicate recording.** When an `INT-` transcript's `sources` frontmatter is missing or unreadable,
   `analysis.source-duplicate` is `unverified` for that transcript, never passed.
6. **Parallel rounds.** Not specially supported: two drafts that pick the same `THM-` number are caught by
   the existing duplicate-id knowledge check; the second renumbers.
7. **A problem citing a draft theme** passes `analysis.problem-evidence`, consistent with citing a draft
   transcript today. Approval order is the human's call.
8. **Evals and attestation.** The plan writes the cases; the paid eval series runs only after the owner
   approves the spend and a `--max-usd` amount; attestations are typed by the owner. Merge happens on the
   owner's word.
9. **Against.** Its references follow the same rules as `Evidence` (existing source, listed in `sources`,
   verbatim quote, interview references pass rule 2). Dropping contradicting evidence cannot be detected by
   B1; the skill text and the B2 rule cover it (B2: a theme whose `Against` omits a contradiction visible in
   the cited sources is `major`).

## Left to the builder

- Exact Polish kind names and section titles in `i18n/pl.yml`.
- How a picture page is referenced when `source_text` has no text for it (the reference must still resolve
  to an existing page of that source).
- Message wording of the checks, test layout, and the eval graders' regexes (critical graders must never
  fail a correct answer, as in problem-frame).
