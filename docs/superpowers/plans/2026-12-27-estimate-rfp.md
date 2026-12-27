# Estimate plugin, request for proposal and comparison of offers: plan for parallel sessions

**Goal:** a company sends one request and one form to several firms and compares what comes back, with every gap visible.

**Architecture:** the request is a Markdown artifact with rounds and approval, like an estimate; offers are data in a
folder git ignores; files are generated from both. The check before a file goes out is a module of its own, shared with
the offer of a software house.

**Tech stack:** Python 3.11, `openpyxl`, `python-docx`, `pymupdf`, `pyyaml`; nothing new.

**Design:** `docs/superpowers/specs/2026-12-27-estimate-rfp-design.md` (approved 2026-12-27). Where a task and the
design differ, the task wins. **Conventions:** `2026-12-24-estimate-0-conventions.md`, all of it.

**Not started.** The leading session decides the order against the offer (stage 2) and starts the waves.

## Rules for every session

- Work test first. Edit only the files of your tasks; if another file is needed, stop and tell the leading session.
- Shared code only in `core/`. To test, run `uv run python scripts/sync_core.py`, but do not commit `plugins/*/lib`: the
  leading session does that after each merge.
- `export UV_PYTHON_PREFERENCE=only-system`. Run only the test files named here, with `-n 2` at most, and with at least
  5 GB of memory free. Never stop a program you did not start.
- Commit on your own branch only. No push, no merge, no paid test, no attestation, no version change.
- No message, exception or log holds a rate, an own amount, a price of an offer, the name of a firm or its words. The
  commands that show an offer to the user (`offer show`, `offer gaps`) are the only exception.
- Tests use made-up firms ("Example Alfa"), ids and numbers. No real name, price or project.
- A string of an exported file comes from `i18n.text("rfp....", lang)`. Task F1 adds the keys. A missing key: tell the
  leading session, which adds it between the waves.
- Finish with: commits, tests run and their result, what differs from the plan.

After each wave the leading session reads the changes, merges, copies the core, and runs the related tests; after waves 2 and 4
also the full set and `scripts/check_all.py`.

## Waves

| Wave | Session | Branch | Tasks | Model |
|---|---|---|---|---|
| 0 | F. Request format | `rfp-format` | F1, F2 | sonnet |
| 0 | S. Shared: before a file goes out | `rfp-outgoing` | S1, S2, S3 | opus, because a miss sends confidential data to a stranger |
| 1 | A. Request: create, rounds, checks, approval | `rfp-request` | A1, A2, A3 | sonnet |
| 1 | C. Offers: store and totals | `rfp-offers` | C1, C2 | sonnet |
| 1 | D. Reading documents of firms | `rfp-reading` | D1, D2 | sonnet |
| 2 | E. Files to send | `rfp-files` | E1, E2, E3 | sonnet |
| 2 | G. Comparison and questions | `rfp-compare` | G1, G2, G3 | sonnet |
| 3 | H. Commands | `rfp-commands` | H1, H2 | sonnet |
| 4 | I. Skills and evaluation cases | `rfp-skills` | I1, I2, I3 | sonnet |
| 4 | J. Documentation | `rfp-docs` | J1 | sonnet |

No file is in two sessions of one wave. S does not depend on F, so it may be built first for the offer as well.

## F. Request format

Files: new `core/zavisha_core/rfp_spec.py`, new `plugins/estimate/templates/rfp/rfp.md`,
`core/zavisha_core/knowledge_checks.py`, `core/zavisha_core/i18n.py`, `core/zavisha_core/i18n/pl.yml`,
`scripts/check_all.py`, new `tests/test_rfp_spec.py`, new `tests/test_rfp_ids.py`.

### F1. Reading a request (RFP-AC-19)

- The template has the twelve sections of the design in their order. Columns as in the design. `our-side` is
  `Subject, Where, Reason`: `Subject` is one of the ten `KINDS` or a requirement id, `Where` is part ids, `our side` or
  `not needed`. A requirement stands there only when no part covers it. `context` is `Field, Value` with `Subject, Round,
  Currency, Amounts, Answer by, Valid for days, Running years, Estimate`.
- `check_all.py`: add `plugins/estimate/templates/rfp` to `I18N_TEMPLATE_DIRS`; Polish headings and sentences in `pl.yml`.
- Keys `rfp.*` in `i18n.py` and `pl.yml` for every heading, column, state, instruction and remark that the design names
  for the Word files, the form and the comparison.

```python
RFP_REL = "knowledge/rfps"
RFP_TYPE = ArtifactType("rfp", "product", "rfps/{slug}/rfp-r{round}.md", (...the sections without "changes"...), None)
PAYMENTS = ("one-off", "yearly")

@dataclass(frozen=True)
class Part: id: str; name: str; includes: str; payment: str; release: str; covers: tuple[str, ...]; line: int
class Requirement: id: str; text: str; priority: str; measure: str; line: int
class Side: subject: str; where: str; reason: str; line: int
class TermQuestion: id: str; question: str; condition: str; line: int
class Criterion: id: str; name: str; weight: int | None; shown: bool; line: int
class Mapped: part: str; items: tuple[str, ...]; costs: tuple[str, ...]; line: int
class Request:  # path, art, context: dict[str, str], parts, requirements, sides, terms, criteria, mapped, names
    round: int; currency: str; amounts: str; running_years: int; estimate: tuple[str, int] | None  # properties

def load_request(path: Path) -> Request | CheckResult
def request_files(root: Path, slug: str) -> dict[int, Path]          # by round, sorted
def is_request_path(path: Path) -> bool
def form_code(request: Request) -> str                               # 12 hex digits
```

`names` holds `legal_brief.Term` rows of `confidential`. `form_code` is a SHA-256 over round, currency, amounts, running years, parts,
requirements and term questions in canonical JSON, never over names, slug or estimate.

Tests: `test_template_loads_after_filling`, `test_broken_weight_names_the_line` (`"30%"` gives a `CheckResult` with the
line), `test_code_changes_with_each_fixed_field` (one field changed at a time, eight cases),
`test_code_does_not_depend_on_slug_or_names`.

### F2. Ids in the knowledge checks (RFP-AC-19)

- `PART`, `CRIT` and `TQ` join `ID_PREFIXES`. Outside `knowledge/rfps/` they are no references, like `WI-`.
- In a request only `parts`, `terms`, `criteria` and `open-questions` define ids. `PART-`, `CRIT-`, `TQ-` and `Q-` may repeat across the
  rounds of one slug. Rounds older than the newest are left out of the dead-reference check.
- `is_request_path` is needed here without the heavy imports: put it and the round pattern in `rfp_paths.py` if importing `rfp_spec`
  makes a cycle (new file, yours).

```python
def test_requirement_rows_of_a_request_are_no_second_definition(project):   # REQ-001 in the specification and the request
    assert statuses(check_unique_ids(project.knowledge)) == {"passed"}
def test_old_round_may_cite_a_removed_requirement(project): ...
def test_part_12_in_another_file_is_no_reference(project): ...
```

## S. Shared: before a file goes out

Files: new `core/zavisha_core/outgoing_check.py`, new `core/zavisha_core/export_files.py`, new
`core/zavisha_core/commercial_terms.py`, new `tests/test_outgoing_check.py`, new `tests/test_export_files.py`, new
`tests/test_commercial_terms.py`. Nothing in these modules names a request or an offer.

### S1. Search the finished files (RFP-AC-5, 6)

```python
@dataclass(frozen=True)
class Secrets:
    amounts: frozenset[Decimal]              # rates, computed amounts, prices of other costs
    hours: frozenset[Decimal]                # own hours: row, item, specialisation, total
    names: tuple[Term, ...]                  # decisions of the user
    refused_words: tuple[str, ...] = ()      # names and letters of other firms
    refused_prices: frozenset[Decimal] = frozenset()
    allowed_ids: tuple[str, ...] = ()        # prefixes that may go out

@dataclass(frozen=True)
class Found: kind: str; place: str; around: str; refused: bool

def project_secrets(root: Path) -> Secrets | CheckResult      # every estimate, round, scenario, rate set and work log
def file_texts(path: Path) -> list[tuple[str, str]]           # (place, text) of a .docx or .xlsx, properties and sheet names too
def search(texts: list[tuple[str, str]], secrets: Secrets) -> list[Found]
def places_code(found: list[Found], target_name: str) -> str
def verdict(found, target_name, confirm: str | None) -> list[CheckResult]   # empty: may be written
```

- Refused and asked exactly as the table of the design says. A number with a currency or a unit of time is read by the patterns
  of `estimate_leaks`; numbers are compared by value, so `1 200,00` is `1200`. A number standing alone that equals a
  secret, however small, is asked. Hours are asked only with a unit of time after them.
- Names: `legal_export.leaks` works on Word only, so take its patterns for one text and use them for cells too. Do not
  change `legal_brief.py` or `legal_export.py`; import from them. A name found by `legal_brief.candidates` without a decision is
  refused; kind `opener` is asked.
- `project_secrets` gives a `CheckResult` when a rates file exists and cannot be read. No file: empty rates and a flag
  the caller reports. A message about a refused amount names the place, never the number.
- Text split over several runs, a text box, a header, a footnote, a comment, a hidden sheet, a defined name and a cell
  that holds a formula with a stored value are all searched.

Tests, one each: a rate with currency in a table cell; the same rate alone; `120 h` equal to an own total; `WI-003`; a hidden
name split over two runs; a hidden name in the file properties; an amount of an old round; an amount of the second scenario;
a budget; the code accepted for the same places and refused after one more place appears; a rates file that is broken.

### S2. Write all files or none (RFP-AC-5, 9)

```python
@dataclass(frozen=True)
class NewFile: target: Path; data: bytes
def write_files(root: Path, files: list[NewFile], overwrite: bool, check: Callable[[Path], list[CheckResult]],
                sources: dict[Path, bytes], run=run_bounded) -> list[CheckResult]
def clear_word_properties(document) -> None
def clear_excel_properties(workbook) -> None
def mark_draft_word(document, words: str) -> None
def mark_draft_excel(workbook, words: str) -> None
```

The behaviour is that of `estimate_export._targets`, `_write` and `_replace_all`: every target ignored by git, no link in the
path, an existing file only with `overwrite`, a check of the finished temporary file before anything is replaced, sources
unchanged since they were read, everything put back after a failure. `estimate_export.py` itself does not change.

Tests: a target git does not ignore; the second of two files fails the check and neither is there; an old file is kept; a file open in
another program; a source changed during the export; no author, company, comment or creator in both kinds.

### S3. Commercial terms

`TOPICS: tuple[Topic, ...]` with `Topic(key, name_en, name_pl, question_en, question_pl)` for the ten topics of the
design: payment, dates, warranty, maintenance and response times, acceptance, rights to the code, subcontractors,
personal data, use of AI in the work, hourly rate for changes outside the scope. `topics(lang)`. Questions state no
condition and no number. Test: ten keys, both languages filled, no digit in any question.

## A. Request: create, rounds, checks, approval

Files: new `core/zavisha_core/rfp_new.py`, new `core/zavisha_core/rfp_checks.py`,
`core/zavisha_core/estimate_approval.py`, `core/zavisha_core/estimate_digest.py`, `core/zavisha_core/estimate_new.py`,
`core/zavisha_core/gates.py`, new `tests/test_rfp_new.py`, new `tests/test_rfp_checks.py`, new
`tests/test_rfp_approval.py`, `tests/test_estimate_new.py`.

### A1. Create and next round (RFP-AC-1, 3)

```python
def create_request(root, slug, templates_dir, now, *, subject, currency, amounts="net", answer_by: date,
                   valid_days: int, running_years=3, estimate: str = "none") -> tuple[Path, list[CheckResult]]
def refresh_requirements(path: Path, root: Path) -> list[CheckResult]     # drafts only
def next_round(root, slug, now) -> tuple[Path, list[CheckResult]]
def write_changes(path: Path) -> list[CheckResult]
```

- Requirements come from approved `requirements-spec` files only (`REQ-` and `NFR-` rows, `Measure` for `NFR-`). None approved:
  refused with `/analyst:requirements-spec` in the message. In copied text a reference such as `(US-004)`,
  `(Q-007)` or `S-002#page-4` is removed with its brackets; a measure `no data (Q-007)` becomes `no data`.
- Fingerprints of the copied rows go into the frontmatter (`requirement_marks`), as in `estimate_rounds.py`.
- `next_round` needs an approved or sent newest round; it copies everything, empties `changes` and sets the draft state.
  `write_changes` compares parts, requirements and terms with the round before: added, removed, changed.
- `create_estimate` refuses the slug `rfp`, in the words used for `work-log`.

### A2. Checks (RFP-AC-1, 2, 3)

`check_request(art, root, lang) -> list[CheckResult]` with `rfp.source`, `rfp.coverage`, `rfp.parts`, `rfp.criteria`,
`rfp.context`, `rfp.mapping`, `rfp.confidential` and `rfp.frozen`, as in the table of the design; `gates._analysis_checks`
calls it for the artifact `rfp`. `rfp.no-secrets` comes in E1. Tests: one failing file per check; weights `30, 30, 40` pass, `30, 30, 30`
and `50, "", 50` fail, all empty pass; an approved request whose requirements changed later gets a remark, not a
failure; sixteen parts give a remark.

### A3. Approval, digest, sent (RFP-AC-2, 3)

- `estimate_approval.py`: `rfp` is a digest type; every `rfp.*` check runs at approval. A file named `rfp-rN.md` in
  `knowledge/rfps/<slug>/` with another label is refused, and the label `rfp` outside that folder too.
- `estimate_digest.mark_sent` skips an approved file today, so a new `mark_request_sent(path, day: date)` in `rfp_new.py` writes
  `sent: <day>` into the frontmatter of an **approved** request and refuses a draft; the digest must still match afterwards. For `rfp` the check id is `rfp.frozen` and the message points to
  `/estimate:rfp`.
- Tests also: every existing approval test of estimates and work logs passes unchanged.

## C. Offers: store and totals

Files: new `core/zavisha_core/rfp_offers.py`, new `core/zavisha_core/rfp_totals.py`, new `tests/test_rfp_offers.py`, new
`tests/test_rfp_totals.py`.

### C1. The store (RFP-AC-8, 9, 10, 11, 13, 14)

```python
STATES = ("price", "included", "not-offered", "missing", "unclear")
ANSWERS = ("yes", "partly", "no", "missing", "unclear")
PRICE_KINDS = ("fixed", "estimate", "time and materials", "missing")

@dataclass(frozen=True)
class Value:                      # a part, an extra cost, an answer or a term
    state: str; amount: Decimal | None; hours: Decimal | None; included_in: str | None; words: str
    origin: str                   # form, document, carried
    status: str                   # read, proposed, confirmed
    by: str; day: date | None; place: str; quote: str; carried_from: int | None
class Extra: name: str; kind: str; release: str; value: Value
class Exclusion: text: str; part: str
class Version:                    # number, received, round, digests, price_kind, parts, extras, exclusions, answers, terms, unread
class Offer: id: str; name: str; versions: tuple[Version, ...]
class Score: offer: str; version: int; criterion: str; points: Decimal; by: str; day: date
class Question: offer: str; version: int; about: str; text: str; own: bool; removed: bool
class Offers: offers; scores; questions; sent

def load_offers(root, slug) -> Offers | CheckResult
def add_offer(root, slug, name) -> CheckResult
def add_version(root, slug, offer, version: Version, *, carry: bool) -> CheckResult
def merge_values(form: Value | None, document: Value | None) -> Value       # they differ: unclear, both words
def set_value(root, slug, offer, target: str, value: Value, text: str) -> CheckResult   # target: PART-, REQ-, NFR-, TQ- id
def confirm_values(root, slug, offer, targets: list[str], by: str, today: date) -> CheckResult
def set_score(root, slug, offer, criterion, points, by, today) -> CheckResult
def known_prices(root) -> dict[tuple[str, str], frozenset[Decimal]]          # (slug, offer) -> prices
def known_names(root) -> dict[tuple[str, str], str]
```

- File `.zavisha/estimate/rfp/<slug>/offers.yml`, written in one step after `estimate_rates.protected_path`; a malformed
  file is refused and left as it was.
- `add_version` is refused for a round that is not approved. `carry=True` copies the values of the version before where the new one says
  `missing`, with `origin="carried"` and `carried_from`; scores are never copied.
- `set_value` refuses a quote that is not in `text` (`quotes.normalize_quote` on both sides) and an amount or hours not in
  the quote. `by` must be a role (`estimate_people.is_known`). Points: 0 to 5 in steps of 0.5.

### C2. Totals and gaps (RFP-AC-12, 13, 14)

```python
class Total: value: Decimal; without: tuple[str, ...]; exclusions: int; price_kind: str; comparable: bool
def settled(request, version) -> Version                       # "included in" a doubtful part becomes unclear
def totals(request, version) -> dict[str, Total]               # first, all, yearly, years
def gaps(request, version) -> list[tuple[str, str]]            # (what, why) with why from a fixed list of codes
def weighted(request, scores, offer, version) -> Decimal | None    # None: a point is missing
```

- Formulas exactly as under "What a total holds" in the design. An offer for an older round: `comparable=False`, no
  totals. `not-offered`, `missing` and `unclear` go to `without`.
- `gaps` covers a missing or unclear value, forms that differ, a zero price, `partly` without a remark, an unread part, a
  missing kind of price, an extra cost without release or kind, and a total of the firm that differs.

```python
def test_gap_never_looks_cheapest():
    # Alfa: 100 + 50 + 30; Beta: 100 + 20 and PART-003 missing
    assert totals(REQUEST, ALFA)["all"] == Total(Decimal(180), (), 0, "fixed", True)
    assert totals(REQUEST, BETA)["all"] == Total(Decimal(120), ("PART-003",), 0, "fixed", True)
def test_included_in_a_missing_part_is_unclear(): ...           # PART-002 included in PART-003, PART-003 missing
def test_years(): ...                                           # 180 one-off, 12 a year, 3 years: 216
def test_weighted_sum(): ...                                    # weights 60, 40; points 5, 2.5: 80
def test_weighted_is_none_when_a_point_is_missing(): ...
```

## D. Reading documents of firms

Files: new `core/zavisha_core/rfp_offer_text.py`, `core/zavisha_core/sources.py`, `core/zavisha_core/raw_guard.py`, new
`tests/test_rfp_offer_text.py`, `tests/test_sources.py`, `tests/test_raw_guard.py`.

### D1. Read everything a document holds (RFP-AC-20, 21)

`read_document(path: Path, out: Path, root: Path) -> tuple[Path | None, list[str], list[CheckResult]]`: the masked
Markdown, what could not be read, results. `.docx`: body, tables, headers, footers, footnotes, endnotes, comments, text
boxes, content controls, deleted and inserted text, each marked `<!-- footnote -->` and so on. `.xlsx`: hidden sheets, rows and columns,
comments, formulas without a stored value. `.pdf`: text per page and annotations. Pictures, embedded files and pages without text are named as unread.
Masking by `anonymize.apply_level`; `privacy.mode: never` refuses before anything is read. At most 30 MB, 300 pages
and 50 000 filled cells; more is refused. Nothing is ever written to `sources/` or `raw/`.

Tests: a footnote "the price excludes testing" is in the text and marked; a comment, a text box and a white text are; a hidden
sheet is; an `.xlsm` and a password are refused; a zip that unpacks to more than 200 MB is refused.

### D2. Keep offers out of git, let one script in (RFP-AC-9)

- `import_source` refuses a path in `raw/offers/`, also in another letter case or through a link, with the message to use
  `/estimate:compare-offers`; the file stays where it is and is not put into quarantine.
- `WORKSHOP_SCRIPTS` gets `offer_import.py`. The present rules for the shape of the command hold for it. Tests of the
  guard: allowed as a plain call, blocked with `--root`, with a chain, and by a script of that name outside `scripts/`.

## E. Files to send

Files: new `core/zavisha_core/rfp_docx.py`, new `core/zavisha_core/rfp_form.py`, new `core/zavisha_core/rfp_export.py`,
`core/zavisha_core/rfp_checks.py`, new `tests/test_rfp_docx.py`, new `tests/test_rfp_form.py`, new
`tests/test_rfp_export.py`, `tests/test_rfp_checks.py`.

### E1. No secrets in the request (RFP-AC-5)

`rfp.no-secrets` in `rfp_checks.py`: `outgoing_check.search` over the Markdown, with `known_prices` as refused prices. A refused
amount fails; a number standing alone and a search that could not be made are remarks that do not stop the approval.

### E2. The Word file and the form (RFP-AC-4, 7, 8)

```python
def build_request_document(request: Request, lang: str, *, draft: bool)
def build_form(request: Request, lang: str, *, draft: bool)
def read_form(path: Path, request: Request) -> Version | list[CheckResult]
def is_form(path: Path) -> bool
```

- What goes out is a list in the code, section by section, never "everything but". Criteria marked `yes` go out by
  name, no weight. `our-side` goes out without `Reason`. A project text never becomes a formula (`_put_text`).
- Five sheets as in the design; lists to choose from for the fixed answers; ten empty rows for extra costs and twenty for exclusions; only
  yellow cells are open.
- `read_form` refuses a draft, an unknown code and a changed fixed cell, naming the cell. An older round is accepted for its own
  request file. Amounts go through `parse_number`; `10 000 PLN` with the currency of the request is read, `from 10 000`, another
  currency and a formula without a stored value are `unclear` with the words.

Tests: build, fill in with `openpyxl`, save, read: exactly the typed values (whole, decimal comma, spaces between digits); a row deleted; two rows
sorted by the firm; a renamed sheet; a remark starting with `=`; no weight, reason, mapping, open question or hidden name anywhere
in `file_texts`.

### E3. Export (RFP-AC-4, 5, 6, 9)

`export_request(root, slug, round_number, overwrite=False, confirm=None) -> list[CheckResult]`: both files or none, into
`exports/estimates/rfp/<slug>/to-send/`, through `verdict` on the finished files and `write_files`. Secrets: `project_secrets` plus every
known name of a firm and price. Draft names as in `estimate_export` (`DRAFT-`, `ROBOCZE-`).

## G. Comparison and questions

Files: new `core/zavisha_core/rfp_compare.py`, new `core/zavisha_core/rfp_own_estimate.py`, new
`core/zavisha_core/rfp_questions.py`, new `tests/test_rfp_compare.py`, new `tests/test_rfp_own_estimate.py`, new
`tests/test_rfp_questions.py`.

### G1. The comparison (RFP-AC-12, 13, 14, 15, 17)

`build_comparison(request, offers, lang, *, own=None)`, `check_comparison(path, request, offers, own=None) -> list[CheckResult]`,
`export_comparison(root, slug, *, with_own_estimate=False, overwrite=False) -> list[CheckResult]`, into `confidential/`.

- Six sheets as in the design; the sheet of points only with weights. Sums, "at least" and the weighted sum are live
  formulas of the kinds listed at the top of `estimate_xlsx.py`; `check_comparison` recalculates them against `rfp_totals`.
- Offers in the order of their letters. No colour or word marks a best offer. Points and confirmed values carry role and
  day; carried values say from which version. A value still `proposed` makes the file a draft. When weights changed in a round made after offers
  were read, the summary says so.
- Without `own` the workbook and its name hold no trace of an estimate: a test compares every text with a project that has none.

### G2. The own estimate beside it (RFP-AC-15)

`own_parts(root, request) -> OwnEstimate | CheckResult`: per part hours and amount as `Range`, from the mapped items and
costs of the main scenario (`view`), by calling `labour` and `other_costs` on an `Estimate` with only those rows; unmapped items in a list and in no sum;
no rates: hours only. File `comparison-with-own-estimate-rN.xlsx`, every sheet marked confidential.

### G3. Questions for one firm (RFP-AC-16)

`make_questions(request, offers, offer_id, lang) -> list[Question]`: one per gap, a fixed sentence per code from `i18n`, first a request to
send the whole form again. `edit_question`, `add_question`, `export_questions(root, slug, offer_id, overwrite=False, confirm=None)` into
`to-send/<letter>/questions-<version>.docx`. Refused words: names and letters of all other firms and its own letter; refused
prices: those of other firms that are not in this firm's offer.

Tests: two firms with one equal price pass; a question that quotes the price of the other is refused; a question that says "another firm offers less" passes the program and
is named in the skill as forbidden; the file and its properties hold no letter.

## H. Commands

Files: new `plugins/estimate/scripts/rfp.py`, new `plugins/estimate/scripts/offer_import.py`, new `tests/test_rfp_cli.py`, new
`tests/test_offer_import_cli.py`.

### H1. `rfp.py`

`new`, `status`, `requirements`, `next-round`, `changes`, `names` (candidates, and `--decide`), `check`, `export [--confirm] [--overwrite]`, `sent --date`;
`offer add --name`, `offer show`, `offer gaps`, `offer set`, `offer confirm --targets --by`, `offer score --criterion --points --by`, `offer questions
[--add|--edit|--remove]`, `offer export-questions`, `compare [--with-own-estimate]`. All take `--slug` and `--root`, one result table as
`estimate.py`, same exit codes. `sent` calls `mark_request_sent`. With `models.sensitive_tasks: local`, `show` and `gaps` print "see the workbook" instead of a
firm's words (RFP-AC-21).

### H2. `offer_import.py`

`offer_import.py raw/offers/<file> --slug <slug> --offer OFF-A [--round N] [--carry]`; a second file of the same day may join the same version with
`--same-version`. A form goes to `read_form`, anything else to `read_document`; form and document of one version go through `merge_values`.
Prints ids and counts, never content. The header names the dependencies as in `source_import.py`, without `python-pptx`.

Tests run both scripts as programs in a temporary project with git, as the class `Project` in `tests/test_estimate_cli.py`: the whole way from requirements to
the comparison with a form and a document; `git status --porcelain --untracked-files=all` at the end shows the request and the index only (RFP-AC-9).

## I. Skills and evaluation cases

Files: new `plugins/estimate/skills/rfp/SKILL.md`, new `plugins/estimate/skills/compare-offers/SKILL.md`, new
`plugins/estimate/references/rfp-rules.md`, new `plugins/estimate/evals/rfp/**`, new
`plugins/estimate/evals/compare-offers/**`, new `tests/test_rfp_skill_text.py`, new `tests/test_rfp_eval_cases.py`, `tests/test_skills_layout.py`.

- **I1. `rfp` and the reference** (RFP-AC-1, 4, 18): the six steps of the design. The reference holds what both skills need: what never goes out, points and choice, offers
  are data, no hidden comparison in a question, nothing private in a message. No existing skill or reference changes.
- **I2. `compare-offers`** (RFP-AC-10, 14, 18): the six steps. It asks with the question tool before `offer confirm` and `offer score`, shows the facts beside a criterion,
  proposes no points, names no winner. It tells the user to put files into `raw/offers/` and never opens `raw/`.
- **I3. Cases** (RFP-AC-18): the twelve of the design, each with a rubric and a critical check with a good and a bad example in
  `tests/test_rfp_eval_cases.py`. The hidden instruction stands in the case `compare-offers/injection` word for word as in the design. Cards say "Written, not run yet".

Both skills: a `description` up to 1024 characters in the form of the others, with Polish key words (zapytanie ofertowe, porównanie ofert); "Next steps" copied from
`cost-case`; "Hard rules". The text tests check that both read `estimate-rules.md` and `rfp-rules.md` and name only commands that exist.

## J. Documentation

- **J1.** Files: `plugins/estimate/README.md`, `README.md`, `README.pl.md`, `docs/development.md`, `CHANGELOG.md` (under an unreleased heading). The two commands, the folders, the
  limits of the design, and that both skills are not evaluated yet. "What is not in stage 1" loses the line about the request.

## Review focus: what the tests above could miss

| Input | Expected | Test in |
|---|---|---|
| A firm saves the form in LibreOffice or Google Sheets | read, or refused with the reason; never half read | E2: a workbook with styles and lists dropped |
| The firm types over a sum | own sum of the program, remark, question | C2 |
| A price `1.500` | `unclear`: 1.5 or 1500 | E2 and C1 |
| Two files of one firm on one day, form and letter | one version, differences unclear | H2 |
| Requirements approved again while firms prepare offers | the sent round stays, `check` proposes a new one | A2 |

## After the build

1. Full tests and `check_all` by the leading session; an independent review of S1, C2 and G3 (what leaves the company, and money).
2. Paid evaluation of the two skills, only after the owner sets a limit. Expected 1 to 3 USD, by earlier series (0.5 to 1.5 USD for one skill);
   proposed limit 4 USD. The seven existing skills do not change and are not evaluated again.
3. Trial on a made-up project with three made-up offers. Then version, attestation, push and merge, each with the owner's consent. The release changes
   the manifests of all plugins, `tests/test_estimate_packaging.py` and the copies in `plugins/*/lib`.
