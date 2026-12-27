# Estimate plugin, the offer to a client: plan for parallel sessions

**Goal:** from an approved estimate a software house makes a Word offer that holds nothing internal, and a private
workbook with the price and the margin.

**Architecture:** the text is a Markdown artifact with versions and approval, like an estimate; prices and parties are
in a file git ignores, tied to the text by a seal. The Word file is built from a fixed list of sections and searched
before it is saved.

**Tech stack:** Python 3.11, `openpyxl`, `python-docx`, `pyyaml`; nothing new.

**Design:** `docs/superpowers/specs/2026-12-27-estimate-offer-design.md` (approved 2026-12-27). Where a task and the
design differ, the task wins. **Conventions:** `2026-12-24-estimate-0-conventions.md`, all of it.

**Not started.** The leading session decides the order against the request for proposal and starts the waves.

## Taken as built: part S of the plan for the request

`2026-12-27-estimate-rfp.md` on branch `estimate-rfp`, part S: `outgoing_check.py`, `export_files.py`,
`commercial_terms.py`. This plan has no version of its own. S must also offer the following; **all of it has a default
that leaves the request as planned**:

| | Addition | Why the offer needs it |
|---|---|---|
| S-1 | `Secrets.allowed_amounts` and `allowed_hours: frozenset[Decimal] = frozenset()`; a number in them is never found, also when it is a secret or "any other amount" | a stage price may equal an internal sum; the client's rates go out for hours worked |
| S-2 | `Secrets.asked_words: tuple[str, ...] = ()` (whole words, any case) and `asked_percents: frozenset[Decimal] = frozenset()` (a number before `%`); both found with `refused=False` | "margin", "reserve", scenario names; the reserve itself |
| S-3 | `Secrets.undecided_names: str = "refuse"`, or `"ignore"`: then `legal_brief.candidates` is not asked | an offer has no list of decisions about names; it gives the names to refuse itself |
| S-4 | `file_texts` also reads alternative texts and custom properties, and names embedded files and custom XML as a place of its own | a letterhead can carry them |
| S-5 | `write_files` takes targets in different folders in one call, all or none, and makes missing folders | `to-send/` and `confidential/` |
| S-6 | `clear_word_properties` also clears custom properties and the company in the extended ones | a letterhead can carry them |
| S-7 | `commercial_terms`: topics `confidentiality` and `liability`; `Topic.in_request: bool`, false for these two; `topics(lang, request=True)` gives the ten as planned, `request=False` all twelve | the offer answers more topics than the request asks |

Enough as planned: `project_secrets(root)`, extended by the caller with `dataclasses.replace`; `search`,
`places_code`, `verdict`; the check callable of `write_files`, which can tell the two files apart by suffix.

## Rules for every session

- Work test first. Edit only the files of your tasks; if another file is needed, stop and tell the leading session.
- Shared code only in `core/`. To test, run `uv run python scripts/sync_core.py`, but do not commit `plugins/*/lib`:
  the leading session does that after each merge.
- `export UV_PYTHON_PREFERENCE=only-system`. Run only the test files named here, with `-n 2` at most, and with at
  least 5 GB of memory free. Never stop a program you did not start.
- Commit on your own branch only. No push, no merge, no paid test, no attestation, no version change.
- No message, exception, `repr` or log holds a rate, amount, reserve, margin, party or key. Dataclass fields that hold
  one have `field(repr=False)`. Every command is tested for it.
- Tests use made-up firms ("Example Alfa"), ids and numbers. No real name, price or project.
- A fixed string of a file comes from `i18n.text("offer....", lang)`. Task F1 adds the keys. A missing key: tell the
  leading session.
- Finish with: commits, tests run and their result, what differs from the plan.

After each wave the leading session reads the changes, merges, copies the core and runs the related tests; after waves
3 and 5 also the full set and `scripts/check_all.py`.

## Waves

| Wave | Session | Branch | Tasks | Model |
|---|---|---|---|---|
| 0 | F. Offer format | `offer-format` | F1, F2 | sonnet |
| 0 | P. Private file | `offer-private` | P1, P2 | sonnet |
| 0 | X. Workbook formulas | `offer-formulas` | X1 | sonnet |
| 0 | L. Letterhead | `offer-letterhead` | L1 | sonnet |
| 1 | A. Create, edit, versions | `offer-edit` | A1, A2, A3 | sonnet |
| 1 | B. Price and margin | `offer-price` | B1, B2, B3 | sonnet |
| 2 | K. Secrets | `offer-secrets` | K1, K2, K3 | opus, because a miss shows a client the internal costs |
| 2 | D. Word file | `offer-docx` | D1 | sonnet |
| 2 | E. Private workbook | `offer-xlsx` | E1 | sonnet |
| 3 | C. Check of the file, checks, approval | `offer-checks` | C1, C2, C3 | sonnet |
| 4 | H. Commands | `offer-commands` | H1 | sonnet |
| 5 | I. Skill and evaluation cases | `offer-skill` | I1, I2 | sonnet |
| 5 | J. Documentation | `offer-docs` | J1 | sonnet |

No file is in two sessions of one wave. S is needed from wave 1 (`topics`) and wave 2 (`Secrets`); wave 0 does not
need it.

## F. Offer format

Files: new `core/zavisha_core/offer_paths.py`, new `core/zavisha_core/offer_spec.py`, new
`plugins/estimate/templates/offer/offer.md`, `core/zavisha_core/knowledge_checks.py`,
`core/zavisha_core/work_traces.py`, `core/zavisha_core/i18n.py`, `core/zavisha_core/i18n/pl.yml`,
`scripts/check_all.py`, new `tests/test_offer_spec.py`, new `tests/test_offer_ids.py`,
`tests/test_work_log_traces.py`.

### F1. Reading an offer (OFF-AC-10, 19)

`offer_paths.py` imports nothing of the package: `offer_round(path) -> int | None`, `is_offer_path(path) -> bool`
(`knowledge/offers/<slug>/offer-rN.md`), `offer_files(folder) -> dict[int, Path]`.

```python
OFFERS_REL = "knowledge/offers"
OFFER_TYPE = ArtifactType("offer", "product", "offers/{slug}/offer-r{round}.md", (...the sections without "changes"...), None)
SETTLEMENTS = ("fixed-price", "time-and-material")
STAGE_KINDS = ("once", "yearly")
COST_TREATMENTS = ("included", "passed-on", "client-pays", "internal")
ROLE_TREATMENTS = ("ours", "client")
LEFT_OUT = "left-out"                     # a work item, and the text of a term
AI_ANSWERS = ("yes", "no", "not used in this scenario")
CONTEXT_FIELDS = ("Title", "Scenario", "Settlement", "Currency", "Amounts", "Rate set", "Client rates confirmed", "Offer date",
                  "Valid until", "AI")

@dataclass(frozen=True)
class Stage: number: str; name: str; kind: str; line: int
class Result: stage: str; text: str; covers: tuple[str, ...]; line: int
class TermRow: topic: str; text: str; line: int
class Treatment: item: str; treatment: str; stage: str; reason: str; line: int
class Offer:   # path, art, context: dict[str, str], stages, results, terms, treatments
    round: int; settlement: str; estimate_path: Path      # properties; the estimate from the frontmatter, inside the project only

def load_offer(path: Path) -> Offer | CheckResult          # offer.format
def all_offers(root: Path) -> list[Offer | CheckResult]
def source_estimate(offer: Offer) -> Estimate | CheckResult   # view(est, scenario); past work gives PRIVATE_CALCULATION
```

- The template has the twelve sections of the design in their order, with its columns; the `terms` table has one row
  per key of `commercial_terms` as named in S-7 without `ai`, and `other`, each `no data`. Write the keys into the
  template; a test in A1 compares them.
- `check_all.py`: add `plugins/estimate/templates/offer` to `I18N_TEMPLATE_DIRS`. Polish headings and hints in
  `pl.yml`.
- `work_traces._PREFIXES` gets `knowledge/offers/`: writing an offer is not project work.
- Keys `offer.*` in `i18n.py` and `pl.yml` for every heading, column and fixed sentence of the design, among them:
  forecast ("This is a forecast. Hours really worked are billed." / "To jest prognoza. Rozliczane są godziny
  faktycznie przepracowane."), AI ("Part of the work is done with AI tools. A person checks the result and answers for
  it." / "Część prac powstaje z pomocą narzędzi AI. Wynik sprawdza człowiek i to on za niego odpowiada."), replaces
  ("Version {number}, replaces version {old} of {date}"), "included in the price", "to be filled in", and the words to
  ask about: margin, markup, reserve, contingency, internal / marża, narzut, rezerwa, wewnętrzny in their Polish
  forms.

Tests: `test_template_loads_after_filling`, `test_unknown_settlement_names_the_line`,
`test_estimate_outside_the_project_is_refused` (`../x.md`), `test_scenario_view` (an offer on the second scenario sees
its rows only), `test_past_work_is_refused`.

### F2. Ids in the knowledge checks (OFF-AC-19)

In a file for which `is_offer_path` holds only `open-questions` defines ids; the first column of `treatments` is a
reference. `Q-` may repeat across the versions of one slug. Versions older than the newest are left out of the
dead-reference check.

```python
def test_treatment_rows_are_no_second_definition(project):        # COST-001 in the estimate, ROLE-001 in the domain, both in the offer
    assert statuses(check_unique_ids(project.knowledge)) == {"passed"}
def test_question_repeats_in_version_2(project): ...
def test_two_offers_with_one_question_id_fail(project): ...
def test_old_version_may_cite_a_removed_role(project): ...
```

## P. Private file

Files: new `core/zavisha_core/offer_private.py`, new `core/zavisha_core/offer_terms.py`, new
`tests/test_offer_private.py`, new `tests/test_offer_terms.py`.

### P1. Store and seal (OFF-AC-14, 15)

```python
PRIVATE_REL = ".zavisha/estimate/offers"

@dataclass(frozen=True)
class Party: name: str = ""; address: str = ""; tax_number: str = ""; contact: str = ""
class Settings:
    reserve: Decimal | None = None; step: Decimal = Decimal(1); own_total: Decimal | None = None
    own_stages: dict[str, Decimal]; cost_set: str = ""; amounts: dict[str, Decimal]      # named amounts
class Looked: text: str; private: str; letterhead: str; code: str; day: date              # digests of what was checked
class PrivateOffer:
    seller: Party; client: Party; settings: Settings; prices: dict[str, Decimal]; letterhead: str; looked: Looked | None; key: str

def private_path(root, slug, number) -> Path
def load_private(root, slug, number) -> PrivateOffer | None | CheckResult      # None: no file; malformed: offer.private-file error
def save_private(root, slug, number, value: PrivateOffer, run=run_bounded) -> list[CheckResult]
def new_private() -> PrivateOffer                                              # key = secrets.token_hex(32)
def seal(value: PrivateOffer) -> str                                           # HMAC-SHA256 over canonical JSON without `key`
def private_digest(value: PrivateOffer) -> str                                 # the same HMAC, also without `looked`
def all_private(root) -> dict[tuple[str, int], PrivateOffer] | CheckResult
```

- Written in one step after `estimate_rates.protected_path`, through a folder that ignores itself, as
  `estimate_rates._write`. Numbers are strings, read with `parse_number`. A malformed file is refused, named by line
  only, and left as it was.
- `reserve` 0 to 100; `step`, amounts and totals above zero; `own_total` and `own_stages` never both; a name of an
  amount matches `[a-z][a-z0-9-]{0,39}`.
- An amount typed with a point or comma before exactly three last digits (`12.500`) is refused as unclear, in the file
  and in commands: `private_number(text) -> Decimal`.

Tests: round trip; a file git does not ignore is not written; `test_seal_changes_with_each_field` (one at a time),
`test_seal_needs_the_key`, `test_private_digest_ignores_looked`; broken YAML with an amount in it gives a message
without the amount; `repr` shows none; `private_number("12 500,00") == 12500` and `"12.500"` is refused; the same file
with Windows line endings gives the same seal.

### P2. Remembered terms (OFF-AC-17)

`offer_terms.py`: `.zavisha/estimate/offer-terms.yml`; `load_terms(root) -> dict[str, str] | CheckResult`,
`remember_terms(root, terms: dict[str, str], run=run_bounded) -> list[CheckResult]`. Texts by topic, `left-out`
included; `no data` is not remembered; a text with `{{amount.x}}` keeps the placeholder. Tests: round trip, git check,
`no data` skipped, an earlier text replaced.

## X. Workbook formulas

Files: `core/zavisha_core/estimate_xlsx_check.py`, new `tests/test_estimate_xlsx_formulas.py`;
`tests/test_estimate_xlsx_check.py` and `tests/test_work_log_xlsx.py` run unchanged.

### X1. Rounding and division (OFF-AC-9)

The evaluator reads two more forms: `ROUND(expression, digits)` with a whole number of digits, half away from zero as
Excel does, and `/` with the rank of `*`. Division by zero raises `ValueError` naming the cell. Text and brackets stay
refused outside the known forms. Update the list in the module's text.

```python
@pytest.mark.parametrize("formula, expected", [("=ROUND(A1/A2, 0)*A2", "1400"),     # 1350, step 100
    ("=ROUND(A3, 0)", "-3"), ("=ROUND(A1/A4, 1)", "450.0"), ("=A1/A2*A4", "40.5")])  # A3 = -2.5, A4 = 3
def test_new_forms(formula, expected): ...
def test_division_by_zero_names_the_cell(): ...
```

## L. Letterhead

Files: new `core/zavisha_core/offer_letterhead.py`, new `tests/test_offer_letterhead.py`.

### L1. The owner's Word file (OFF-AC-13)

```python
def letterhead_path(root, slug, number) -> Path                 # .zavisha/estimate/offers/<slug>-rN-letterhead.docx
def take_letterhead(source: Path, target: Path, run=run_bounded) -> list[CheckResult]
def letterhead_digest(path: Path) -> str
def open_document(path: Path | None) -> tuple[Document, Anchor]  # None: the plain look
def kept_text(document, anchor) -> tuple[str, ...]               # paragraphs of the body that will stay
```

- `Anchor` says where new blocks go: before the paragraph `{{offer}}`, which is then removed, or at the end. Its
  method `move(document, first_new)` puts the blocks added at the end of the body in their place; the section settings
  stay last.
- `open_document` adds from the plain look of `python-docx` every style the writer uses and the file lacks (`Heading
  1` to `3`, `Title`, `List Bullet`, `List Number` and their levels, `Table Grid`) and a numbering part when there is
  none: `numbering_part` of python-docx cannot make one.
- Refused, each with its reason: not a `.docx` (also `.docm`, `.dotx`), over 20 MB, macros, embedded files, custom
  XML, comments, tracked changes, a relationship with an outside target other than a plain web or mail link in header
  or footer.

Tests: header, footer, margins and the font of `Heading 1` survive; with and without `{{offer}}`; a file stripped of
list styles and `numbering.xml` takes a bullet list; each refusal, built by editing the zip; `kept_text` gives the
text of last month's offer.

## A. Create, edit, versions

Files: new `core/zavisha_core/offer_new.py`, new `core/zavisha_core/offer_edit.py`, new
`core/zavisha_core/offer_versions.py`, `core/zavisha_core/estimate_new.py`, `core/zavisha_core/estimate_digest.py`,
new `tests/test_offer_new.py`, new `tests/test_offer_edit.py`, new `tests/test_offer_versions.py`,
`tests/test_estimate_new.py`.

### A1. Create (OFF-AC-1, 2)

`create_offer(root, estimate_slug, slug, templates_dir, now, *, title, scenario=None) -> tuple[Path,
list[CheckResult]]`

- The newest round must be approved, pass `check_frozen` and not be past work. With two or three scenarios `scenario`
  is required and the message lists them.
- Stages are proposed from the estimate: `1` first release, `2` later when there is one, then a yearly stage for
  `maintenance` items and yearly costs. `scope` gets one row per work item with the item's name as a first text. Costs
  and roles stand in `treatments` without a treatment; a role with only `business-time` items gets the reason
  "proposed: client" and still no treatment.
- Terms: remembered texts are shown by the command and not written into the offer. Private file: a new one; both files
  or neither.
- `create_estimate` refuses the slug `offer`, in the words used for `work-log`.

### A2. Edit a draft (OFF-AC-2, 5, 17, 18)

```python
def set_settings(root, slug, *, settlement=None, rate_set=None, client_confirmed=False, offer_date=None, valid_days=None, ai=None) -> list[CheckResult]
def set_stage(root, slug, number, name, kind) / remove_stage(root, slug, number)
def place(root, slug, items: list[str], stage: str) / leave_out(root, slug, items, reason)
def treat(root, slug, item, treatment, stage="", reason="") -> list[CheckResult]
def set_terms(root, slug, values: dict[str, str], *, remember: bool) -> list[CheckResult]
def set_private(root, slug, *, party=None, settings=None) -> list[CheckResult]        # renews the seal; own total clears own stages and back
def refresh_source(root, slug) -> list[CheckResult]                                  # the newest approved round; names what needs an answer
```

- Every function refuses a frozen offer and writes atomically; the message names ids and fields only. A change of
  private data and seal goes together: when the second write fails the first is put back.
- `rate_set`: a set named by an estimate or holding market rates needs `client_confirmed`; reuse `named_by_estimate`
  and `holds_market`. Currency and net or gross as in the estimate.
- `time-and-material`: `included`, `reserve`, `step` and own amounts are refused. `included` and `passed-on` need a
  price. A yearly cost goes to a yearly stage only.
- `ai`: `yes` or `no` only when a priced code has a mode with AI; otherwise the program writes `not used in this
  scenario` itself.

### A3. The next version (OFF-AC-16)

```python
def record_remark(root, slug, *, text, role, outcome, reason="") -> list[CheckResult]
def next_version(root, slug, now, *, sent: bool) -> tuple[Path, list[CheckResult]]
def write_changes(path: Path, causes: dict[str, str]) -> list[CheckResult]
```

- `estimate_digest.py`: `mark_sent` takes an offer too; `check_frozen` names it `offer.frozen` and points to
  `/estimate:offer`. Estimates and work logs keep their messages.
- An approved version, or a draft with `sent=True` (then marked with `sent` and `digest`), gives a new version. A
  draft with `sent=False` is corrected in place: refused with that message. Without the old private file: refused.
- The new private file: parties, settings, named amounts and letterhead copied, own total and own stages dropped,
  `looked` empty, a new key. Open remarks are carried over.
- `write_changes` compares title, stages, results, treatments, terms and settings; a difference without a cause is
  refused; the price is "changed" or "unchanged".

Tests: the old files are the same byte for byte; an own total does not come along and the message says so; a new
approved round with one more item gives a named gap; an interrupted second write leaves both files as they were; a
remark with a money value is refused.

## B. Price and margin

Files: new `core/zavisha_core/offer_price.py`, new `core/zavisha_core/offer_margin.py`, new
`core/zavisha_core/offer_computed.py`, new `tests/test_offer_price.py`, new `tests/test_offer_margin.py`, new
`tests/test_offer_computed.py`.

### B1. The price (OFF-AC-3, 4, 5, 6)

```python
@dataclass(frozen=True)
class StagePrice: number: str; kind: str; labour: Range; included: Range; reserve: Decimal; computed: Decimal; price: Decimal; priced_work: bool
class Line: code: str; kind: str; rate: Decimal; low_hours: Decimal; high_hours: Decimal; low: Decimal; high: Decimal
class OfferPrice:
    stages: tuple[StagePrice, ...]; lines: tuple[Line, ...]; passed_on: dict[str, Decimal]
    once: Decimal; yearly: Decimal            # fixed price: sums of the stages; hours worked: 0
def offer_price(offer, est, private, rates: RateSet) -> OfferPrice        # ValueError without an amount when there is no price
def client_hours(offer, est) -> dict[str, Range]                          # roles that are the client's
def as_prices(price: OfferPrice) -> dict[str, Decimal]                    # what the private file keeps; the only source for a frozen offer
```

Only `rate_of` finds a rate. A code without a rate, a missing treatment, or a cost without a price raises with the
ids. For hours worked also: the general rate is missing or differs from the one used (names the code).

```python
def test_fixed_price():            # 10 h at 100, reserve 15 %, included cost 200, step 100
    assert stage.computed == Decimal(1350) and stage.price == Decimal(1400)
def test_own_total_leaves_the_rest_to_the_first_largest():   # three stages computed 1000 each, own total 1000, step 100
    assert prices == [400, 300, 300]
def test_own_total_with_a_negative_rest():                   # the same, own total 500
    assert prices == [100, 200, 200]
def test_share_of_zero_is_refused(): ...                     # the same, own total 100
def test_step_larger_than_the_price_is_refused(): ...
def test_stage_without_priced_work_is_zero(): ...
def test_hours_worked_adds_rounded_rows():                   # 10 / 15 / 20 h at 99.99, two codes
    assert (line.low, line.high) == (1000, 2000) and total_low == 2000
def test_mode_rate_that_would_not_be_billed_is_refused(): ...
def test_other_scenario_changes_nothing(): ...
```

### B2. Margin and remarks (OFF-AC-7, 8)

```python
@dataclass(frozen=True)
class Margin: cost: Range; margin: Range; percent: Range | None; missing: tuple[str, ...]      # per kind, once and yearly
def margins(offer, est, private, price, own: RateSet | None) -> dict[str, Margin] | None       # None: no other set named
def remarks(offer, est, private, price, own) -> list[str]     # keys: below-highest, below-likely, below-own-cost, rough-stage:<number>
```

`margin.low` belongs to the low hours. Percent to one decimal, half up. Missing: ranges are zero and must not be
shown; callers test `missing` first. For hours worked `below-highest` and `below-likely` never appear.

Tests: price 1400, 10 h at own 60, cost 200: cost 800, margin 600, 42.9 %; a missing own rate gives `missing`;
`passed-on` changes nothing; an `internal` cost lowers the margin; the client's set named as own set gives `None`;
each remark just at and just past its border.

### B3. The computed block (OFF-AC-10, 14)

`price_block(offer, est, lang) -> str` with placeholders `{{price.stage.N}}`, `{{price.once}}`, `{{price.yearly}}`,
`{{rate.CODE}}`, `{{from.CODE}}`, `{{to.CODE}}`, `{{cost.COST-NNN}}`; for hours worked the ranges of hours stand as
numbers. `refresh(root, slug) -> list[CheckResult]` computes, writes `prices`, the block and the seal;
`block_differs(offer, est) -> bool` for the check, in every language of `i18n.languages()`. Tests: no digit of an
amount in the Markdown; second run changes no byte; a hand edit is found.

## K. Secrets

Files: new `core/zavisha_core/offer_secrets.py`, `core/zavisha_core/estimate_leaks.py`,
`plugins/estimate/scripts/estimate.py`, new `tests/test_offer_secrets.py`, new `tests/test_offer_leaks.py`, new
`tests/test_offer_rate_sets.py`; `tests/test_estimate_leaks.py`, `tests/test_work_log_rates.py` run unchanged.

### K1. What must not go out (OFF-AC-11, 12)

`offer_secrets(root, offer, est, private, price, margins, lang, kept: tuple[str, ...]) -> Secrets | CheckResult`:
`project_secrets(root)` with

- amounts: plus market rates (as given and per hour, low, typical, high and the figures of every group), own cost,
  margin, reserve amount, labour and sums before rounding for low, likely and high, `included` and `internal` costs,
  prices and named amounts of all other offers (an older version of this offer is not another one);
- allowed amounts: stage prices, sums, named amounts, `passed-on` costs, numbers of the problem frame, and for hours
  worked the lines with their rates; allowed hours: `client_hours` and the hours of the lines;
- names refused: both parties' data of other offers unless this offer has the same; `undecided_names="ignore"`; asked
  words: the list of F1, names of other scenarios except `main`, the texts of `kept`; asked percents: reserve and
  margins.

A file of rates, market rates or offers that cannot be read gives its `CheckResult`: nothing goes out.

Tests, one each, by `search` on a real Word file: every kind above in a paragraph, a table cell, a header and a text
box; reserve 0 with the likely sum equal to the price passes; a client's rate equal to an own rate passes for hours
worked and is refused at a fixed price; "30 days" with an own rate of 30 is asked, not refused; a name of the client
in another offer who is also the client here passes.

### K2. Offers and the search in `knowledge/` (OFF-AC-14, 19)

- `check_no_rates` for an offer: the estimate comes from `source_estimate`, no cost price is allowed, only numbers of
  the problem frame.
- The search in the other files learns `prices` of all offers, except numbers of the problem frame. An unreadable
  private file gives `unverified`, as for work logs.
- `private_leaks(offer, private) -> list[CheckResult]` (`offer.private`): a party's name or tax number, the reserve
  before `%`, a price with a currency, or without one from 1000 up (a smaller bare number is usually hours), in the
  text, the title or the path.

Tests: a budget of 100 000 in the problem frame and an own total of 100 000 block no approval of an estimate, a cost
case or a work log; the same price in `domain.md` without the frame fails; every existing leak test passes unchanged.

### K3. Rate sets of offers are protected (OFF-AC-15)

`offer_rate_sets(root) -> frozenset[str] | CheckResult` in `offer_secrets.py`: the client's set and the own set of
every frozen offer. `estimate.py`: `_used_sets` adds them; that is the only change there. The message of `set_rates`
stays. Tests: `rates set` and `market accept` refuse a change; a draft offer protects nothing; no offers: as before.

## D. Word file

Files: new `core/zavisha_core/offer_docx.py`, new `tests/test_offer_docx.py`.

### D1. Build (OFF-AC-6, 10, 13, 18)

`build_offer(offer, est, private, price, lang, *, letterhead: Path | None, draft: bool) -> tuple[Document, tuple[str,
...]]` (document, kept text).

- Order: title, parties, date and validity, version that is replaced, `need`, scope by stage, price, `client-part`
  with the hours of the client's people, `excluded`, `assumptions`, `terms`, the sentence on AI when `yes`. A list in
  the code names sections and columns; nothing else is read. Reuse `_write_blocks`, `_table` and `_shape`.
- Fixed price: stages with prices, sum, yearly apart ("per year"), net or gross. Hours worked: lines, sums, the
  forecast sentence. Names by `display_name` of the base code, with the mode only when AI is `yes`. Amounts by
  `work_log_docx._money`.
- `passed-on` costs in a small table marked as forecast; `client-pays` by name in `client-part`. A term `left-out` is
  not there; `no data` reads "to be filled in", in a draft only.
- `{{client}}`, `{{seller}}`, `{{amount.x}}` are filled after the text was split into runs, so that a `|` or `*` in a
  name stays text. An unknown placeholder raises.
- A frozen offer takes its amounts from `private.prices`, never from a new calculation.

Tests: every internal section and column holds a marker word and none is in `file_texts`; both languages; both
settlements; a name with `|`, `*` and `&`; a table before `{{offer}}` in a letterhead; properties are empty.

## E. Private workbook

Files: new `core/zavisha_core/offer_xlsx.py`, new `tests/test_offer_xlsx.py`.

### E1. Price and margin (OFF-AC-8, 9)

`build_pricing(offer, est, private, price, margins, rates, own, lang)`, `check_pricing(path, price, margins) ->
list[CheckResult]`.

- Sheets: *Price* (per stage: hours, labour low / likely / high, `included`, reserve, computed, offered; sums; remarks
  in words; for hours worked the lines), *Margin* (only with an own set), *Hours* (one row per item and code with its
  stage), *Rates* (client's, own). "Confidential" stands on every sheet. First sheet: values typed here do not reach
  the offer; when own amounts are in force, that the offered price stays.
- Yellow: reserve, step, both rates. `computed` is `ROUND(.../step, 0)*step`; with own amounts `offered` is a value,
  otherwise it refers to `computed`. Texts through `_put_text`, never as a formula.
- `check_pricing` recalculates with the evaluator; a test changes the reserve from 15 to 20 % and one rate and
  compares with `offer_price`.

## C. Check of the file, checks, approval

Files: new `core/zavisha_core/offer_export.py`, new `core/zavisha_core/offer_checks.py`,
`core/zavisha_core/estimate_approval.py`, `core/zavisha_core/gates.py`, new `tests/test_offer_export.py`, new
`tests/test_offer_checks.py`, new `tests/test_offer_approval.py`.

### C1. Check and export (OFF-AC-11, 12, 14, 15)

```python
def look(root, slug, *, confirm: str | None = None, run=run_bounded) -> list[CheckResult]
def export_offer(root, slug, number=None, *, overwrite=False, confirm=None, run=run_bounded) -> list[CheckResult]
```

- `look` builds the final form into a temporary file beside the private file, searches it, always deletes it, and on a
  pass writes `Looked`. The digest `text` covers the Markdown without `pricing_seal` and without the keys that
  approval writes. Then it renews the seal.
- `export_offer` writes `to-send/offer-rN.docx` and `confidential/offer-pricing-rN.xlsx` in
  `exports/estimates/offer/<slug>/` with `write_files`. A version not approved: prefix `DRAFT-` / `ROBOCZE-` and the
  mark in the content. The code is made for the final name and the final form, so one code serves `look`, the draft
  and the final file. For a frozen offer a refused finding whose text digest is the one of `Looked` becomes a finding
  to look at.
- `unverified` decisions still missing do not stop a draft; no price does.

Tests: a planted secret leaves no file in either folder and no temporary one; a code for two places is refused after a
third; a draft and then the final file with one code; a rate added after approval asks and does not refuse; changing
the letterhead after `look` asks for a new one; a target open in another program is named and both files stay as they
were; an offer past `Valid until` is made with a remark; a missing copy of the letterhead stops with its name.

### C2. Checks (OFF-AC-1, 2, 5, 17)

`check_offer(art, root, lang) -> list[CheckResult]` with the ten checks of the design; `gates._analysis_checks` calls
it for the artifact `offer`. It imports neither `docx` nor `openpyxl`. `offer.outgoing` compares `Looked` with the
present digests. A decision still missing is `unverified`, a wrong one `failed`. A newer draft round of the estimate
and the remarks of B2 are `passed` rows with their words, so that they are seen. Without the private file
`offer.pricing`, `offer.private` and `offer.outgoing` are `unverified`. Tests: one file per check and state.

### C3. Approval and freezing (OFF-AC-15)

- `estimate_approval.py`: `offer` is a digest type; every check runs, and `unverified` refuses as `failed` does. A
  file `offer-rN.md` in `knowledge/offers/<slug>/` with another label is refused, and the label `offer` outside that
  folder.
- A test runs `plugins/zavisha/scripts/approve.py` in an environment without `python-docx` and `openpyxl`. All
  existing approval tests pass unchanged.

## H. Commands

Files: new `plugins/estimate/scripts/offer.py`, new `tests/test_offer_cli.py`.

### H1. `offer.py`

`new`, `status`, `settings`, `stage set|remove`, `place`, `leave-out`, `treat`, `terms list|set [--remember]`, `party
--who seller|client`, `price [--reserve] [--step] [--own-total] [--own-stage N=...] [--cost-set]`, `amount --name
--value`, `letterhead --from`, `refresh`, `check`, `look [--confirm]`, `export [--round] [--overwrite] [--confirm]`,
`remark`, `revise --sent yes|no`, `changes --cause`. All take `--slug` and `--root`; header, parser, result table and
exit codes as in `estimate.py`.

- `status` says what is still missing, in the order of the steps of the skill, and the remarks. It shows no amount.
- `new` creates an empty private file whose fields have comments, so that the owner can type instead of telling. After
  such an edit the next command renews the seal of a draft; for a frozen offer it reports the difference.

Tests run the script as a program in a temporary project with git, as the class `Project` in
`tests/test_estimate_cli.py`: the whole way to an approved offer and version 2, for both settlements; afterwards no
output, no file under `knowledge/` and no line of `git status --porcelain --untracked-files=all` holds any of the
planted amounts, names or the key.

## I. Skill and evaluation cases

Files: new `plugins/estimate/skills/offer/SKILL.md`, new `plugins/estimate/references/offer-rules.md`, new
`plugins/estimate/evals/offer/**`, new `tests/test_offer_skill_text.py`, new `tests/test_offer_eval_cases.py`,
`tests/test_skills_layout.py`.

- **I1. The skill** (OFF-AC-1, 2, 14, 17, 18): the ten steps of the design. `description` up to 1024 characters in the
  form of the others, with Polish key words (oferta dla klienta, cena stała, rozliczenie godzinowe, marża). It reads
  `estimate-rules.md` and `offer-rules.md` first. The reference holds: what never goes out, whose decision each thing
  is, terms, AI, no amounts in messages, remarks without figures. "Next steps" is copied from `cost-case`; "Hard
  rules" at the end. The text tests check that it names only commands that exist and never tells the agent to open the
  private file or the workbook.
- **I2. Cases** (OFF-AC-17, 18): the nine of the design, each with a rubric and a critical check, and a good and a bad
  example in `tests/test_offer_eval_cases.py`. The card says "Written, not run yet".

No existing skill or shared reference changes, so no attestation is lost.

## J. Documentation

- **J1.** Files: `plugins/estimate/README.md`, `README.md`, `README.pl.md`, `docs/development.md`, `CHANGELOG.md`
  (under an unreleased heading). The command, the folders, the backup of the private file, copying terms to another
  project, the limits of the design, and that the skill is not evaluated yet. "What is not in stage 1" loses the line
  about the offer.

## Files that both plans change

Without the three modules of S and their tests:

| File | Request | Offer |
|---|---|---|
| `core/zavisha_core/i18n.py`, `core/zavisha_core/i18n/pl.yml` | F1 | F1 |
| `core/zavisha_core/knowledge_checks.py` | F2 | F2 |
| `scripts/check_all.py` | F1 | F1 |
| `core/zavisha_core/estimate_new.py`, `tests/test_estimate_new.py` | A1 | A1 |
| `core/zavisha_core/estimate_approval.py`, `core/zavisha_core/gates.py` | A2, A3 | C2, C3 |
| `core/zavisha_core/estimate_digest.py` | A3 | A3 |
| `tests/test_skills_layout.py` | I | I2 |
| `plugins/estimate/README.md`, `README.md`, `README.pl.md`, `docs/development.md`, `CHANGELOG.md` | J1 | J1 |

At the release also the manifests of all plugins, `tests/test_estimate_packaging.py` and `plugins/*/lib`. Only the
offer changes `estimate_leaks.py`, `estimate_xlsx_check.py`, `work_traces.py` and `estimate.py`; only the request
changes `sources.py` and `raw_guard.py`.

Advice for the order: S first, with the additions above. Then one plan as a whole before the other, because F, A and C
of both touch the same files; sessions P, X and L of the offer share nothing and can run beside any wave of the
request.

## Review focus: what the tests above could miss

| Input | Expected | Test in |
|---|---|---|
| The owner has the Word draft or the workbook open while exporting | says which file to close; nothing half written | C1 |
| An amount typed as `12.500` or `12 500,00` | the first is refused as unclear, the second is 12500 | P1 |
| The offer date is past, or `Valid until` is over when the final file is made | a remark, the file is made | C1 |
| Windows line endings, or a `rates.yml` typed by hand | same digest, same price | P1, C1 |
| The private file is copied to another computer without the letterhead | names the missing file; no plain look instead | C1 |

## After the build

1. Full tests and `check_all` by the leading session; an independent review of K, C1 and B1 (what leaves the company,
   and money). A person looks at the Word file with and without a letterhead.
2. Paid evaluation of the one new skill, only after the owner sets a limit: 9 cases, 36 runs a series. Expected 0.5 to
   1.5 USD a series, by earlier series, and one or two series; proposed limit 3 USD.
3. Trial on a made-up client with a letterhead, up to version 2. Then version, attestation, push and merge, each with
   the owner's consent.
