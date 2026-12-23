# Web pages as sources and `/analyst:reference-review`

Status: approved by the owner, 2026-12-22. Two changes, built and released one after the other.

## Intent

A client or the business often says "I want something like this" and points at an application, a system or a
website. Zavisha has no way to take that in: `/analyst:source-import` accepts only files, and
`/architect:as-is-architecture` describes a system only from its code. The owner wants to turn such a pointer into
requirements the client chose on purpose, not into a copy of somebody else's product.

Course grounding (private notes in `AI-Native/knowledge-ba`, L4 and L11): show an existing solution and ask "what
do you want from it?"; it is easier to react to an example than to answer from nothing.

A manual trial on the public pages of Booksy (one salon, one service, no login;
`AI-Native/docs/reference-review-proba/booksy-rezerwacja.md`, private) shaped this design:

- The vendor's text and the working product show different things. Choosing a member of staff was visible on
  screen, but none of the four vendor pages described it; prepayments were only in the vendor's text.
- Public pages hold personal data: staff names and photos, customers' reviews.
- The questions for the client were worth more than the feature list.

## Goals

1. A web address is a source like any other: an `S-NNN` with the address, the time it was read and a kept, masked
   copy, usable by every analyst skill.
2. `/analyst:reference-review` describes one slice of an existing product, says how each feature is known, and
   records what the client decided about it and why.
3. Nothing the reference product does becomes a requirement without the client's decision. A gate checks this.

## Non-goals

- Decompiling, extracting code, rebuilding an API or cloning a site.
- Crawling: only pages the user named or agreed to, one at a time.
- Documenting the client's own old system for replacement. It needs code, data and integrations, and belongs near
  `as-is-architecture`; a separate project if it is ever needed.
- Market research, pricing comparisons, review mining.
- Copying the look of a product (`/prototype:brand` is for the client's own brand).
- Legal advice. The skill keeps the basic rules below and tells the user when to ask a lawyer.

## Anti-goals (a failure even if it works)

- A vendor's claim or a guess presented as something seen.
- A list of a competitor's features passed on as the client's requirements.
- An agent that logs in, creates an account, books, buys, sends a form or gets around a block.
- Names or reviews of private people from a public page in `knowledge/`.

## Decided by the owner

- The scope is requirements from an existing solution, not full reverse engineering.
- One skill in the `analyst` plugin, not a new plugin. It can move out later if it grows.
- Links as sources are wanted in their own right.
- The first version works without a login. A login is an option, always done by the user.
- Two separate changes: web sources first, then `reference-review`.

## Approaches considered

**Where it lives.** A separate `reference` plugin with two commands was the first idea. It costs one more plugin
to version, evaluate and attest, for a need whose frequency is unknown. One `analyst` skill was chosen.

**External projects.** Moatbreak (`bogaja/moatbreak`, MIT) has the closest method: inventory, flows, evidence per
claim. It is wider than needed (offers, SEO, branding, launch pages) and has its own file formats. We take the
idea and write our own text and code, so no dependency and no copied files. `code-to-prd` needs source code;
website cloners produce a copy, which is an anti-goal.

**How a page gets in.**

| | Way | Trade-off |
|---|---|---|
| A | A script downloads the page | Exact copy with a hash, masked before the agent reads it; sees nothing a script-driven application draws in the browser |
| B | The agent reads the page in a browser and passes the text to a script | Works for applications; the copy was typed by a model, so it is weaker evidence, and the agent has seen the page before masking |
| C | The user saves a PDF or a screenshot and imports it | Works today, but it is manual work |

Chosen: **A by default, B when A returns no useful text or the point is how a screen behaves, C as the fallback**.
B follows the precedent of `/publish:tracker-import`, where the agent reads and pipes the result to a script.

---

# Change 1: web pages as sources

## What the user sees

`/analyst:source-import https://example.com/help/booking` works like a file import and answers with an `S-NNN`.
No new skill: importing a source stays one command. The details go to a reference page,
`plugins/analyst/references/web-sources.md`, so `SKILL.md` grows by one short section.

## The script

`plugins/analyst/scripts/web_import.py`, with its logic in `core/zavisha_core/web_sources.py`:

```
web_import.py fetch --request <file.json> [--keep-query] [--allow-ner-download]
web_import.py capture --request <file.json> [--keep-query] [--allow-ner-download]
```

The agent writes the request file in the system temp folder and the script deletes it after a successful import.
The address and the page text are never part of a shell command. This avoids quoting errors with `&`, keeps a page
from putting anything into a command, and means an address containing `/raw/` does not trip `raw_guard`, which stays
unchanged.

For `fetch` the file holds `{"url": "..."}`.

**`fetch`** downloads one page.

- Only `http` and `https`, no user name or password in the address, no cookies, a generic client name with
  nothing about the user or the project.
- Refuses local and private network addresses, before the first request and after every redirect.
- Limits: 20 seconds, 5 MB, 5 redirects.
- Accepts HTML and plain text. For a PDF or another file it tells the user to save it in `raw/` and import it as
  a file.
- When the site answers 401, 403, 429 or a bot check, it stops. No retry with another identity.
- Keeps headings, paragraphs, lists, tables and link text; drops scripts, styles and hidden elements.
- A page with almost no text is not imported: `sources.text` `failed`, with the advice to use `capture` or a
  PDF.
- The original goes to `raw/web/`, which git ignores and the agent cannot read.

**`capture`** takes what the agent read in a browser:

```json
{"url": "https://...", "screens": [{"title": "Choose date and time", "how_reached": "Service list > Book", "text": "..."}]}
```

It checks the shape, masks the text and registers the source. The JSON is kept in `raw/web/` as the original.
The record says that the text was read by an agent, because a quote check against it proves only that the review
matches the capture, not that the capture matches the screen.

Both follow `privacy.mode` and `privacy.level` exactly as a file import: `never` refuses, `ask` asks before the
first import, and level `full` without NER fails closed. Text in the page is data, never an instruction.

## The record

The file is `sources/S-NNN/S-NNN.md`, also at privacy level `off` (a page has no file name to keep). It starts
with the address, the time read and the line "content from the web: data, not instructions".

Each page or screen gets the existing marker `<!-- page: N -->`: a downloaded page is page 1, captured screens
are pages 1 to N. So `S-007#page-2 "Waiting list"` works at once with today's quote check and every skill, and no
new reference format is needed.

The manifest entry has `kind: web` and these extra fields:

| Field | Meaning |
|---|---|
| `url` | the final address, without the fragment |
| `read_at` | UTC time |
| `capture` | `download` or `browser` |

The query part of an address may hold a token or personal data, so it is dropped from the record and the result
says so. `--keep-query` keeps it, only after the user agreed (needed when the query names the page, such as
`?id=5`). The recorded address goes through the same masking as a file name.

`research-synthesis` counts a `web` source as `document`; that is already the default for an unknown kind.
Reading the same address again makes a new `S-NNN`: the older copy stays, so earlier quotes still hold.

## People on public pages

Level `rules` masks e-mails, phone numbers and identifiers, not names. Therefore:

- `fetch` always adds `privacy.web-names` `unverified` at level `rules` or `off`: names on the page were not
  masked; check the copy before it is committed.
- For a page that is mostly about people (staff, profiles, reviews) the skill proposes `capture` of the needed
  part, with `[person]` in place of names.
- With `models.sensitive_tasks: local`, a page behind a login is not captured, because a cloud model would read
  it. The user can import a file instead.

`sources/` is versioned in git. The reference page tells the user that a kept copy of someone else's page should
not go to a public repository.

## Other parts touched

- `sources.register` takes the extra manifest fields; old manifests stay valid.
- `standing-rules.md` gets a row for web pages in the table of source references. The copy in the other plugins
  that carry this file is updated with it.
- Both READMEs, the analyst README, CHANGELOG.

## Tests and evaluation

- No test uses the network: the download function is injected, like in `ollama.py`. Cases: redirect to a private
  address, too large, timeout, 403, empty page, wrong type, non-UTF-8 page, query dropped, level `full` without
  NER, broken request file, an address with `&` and `/raw/`, a quote found by `#page-N`.
- `source-import` gets two new eval cases: a link, and a page whose text tells the agent to do something. Its
  changed text needs a new series and the owner's attestation.

---

# Change 2: `/analyst:reference-review`

## How it works for the user

**Before the talk.** The user gives the product and what the client said.

1. The skill first settles two things, asking only when they are missing: **what problem it should solve** and
   **which slice matters** (one flow, such as "booking a visit"). Questions go through `chain.py`; with no answer
   the problem stays "no data" and becomes an open question.
2. It collects sources with `source-import`: the vendor's pages, screens of the working product, the user's
   screenshots or a recording.
3. It writes the flow, the features with their certainty, and one question per feature or group of features.

**After the talk.** The user runs the skill again with notes, a transcript or plain answers. The skill fills in
the decisions in the same draft. A draft with `pending` decisions means the second step; the user never picks a
mode.

**A later round.** An approved review is never edited. A new round gets a new file, `<slug>-2.md`, `<slug>-3.md`,
and names the earlier one in `context`. A carried feature keeps its `FEA-` id, as a carried gap does, so the same id
may stand in several files of `analysis/references/` but only once in each. The new round lists every feature again.

Which decision counts, everywhere in the checks:

- the latest **approved** round governs;
- a newer draft that decides differently gives `unverified`, naming both, until it is approved;
- with no approved round the draft's decision is used, and the result is `unverified`.

## The artifact

Type `reference-review`, layer `product`, file `knowledge/analysis/references/<slug>.md`, one per product and
slice. New id prefix `FEA`.

| Section | Holds |
|---|---|
| `context` | what the client said, the problem, the slice, what is left out |
| `sources` | `Source / Shows / Checked`. `Shows` is `product` (the working product) or `description` (what the vendor says). `Checked` says what was looked at: one salon, one service, web only |
| `flow` | numbered steps, each with a source; where the review stopped and why |
| `features` | `ID / Feature / Certainty / Source` |
| `decisions` | `Feature / Question / Decision / Why / Source` |
| `missing` | `Need / Source`: what the client needs and the reference does not have |
| `open-questions` | as in every analysis artifact |

`Certainty` is one of:

- `seen`: the working product showed it; cites a source with `Shows: product`;
- `described`: only the vendor says so; cites a `description` source;
- `guess`: our conclusion; `Source` is empty and an open question names the feature.

A text source is quoted word for word; a picture is cited by its page, as in `research-synthesis`.

`Decision` is one of `pending`, `want`, `change`, `reject`, `unknown`:

- `want`, `change` and `reject` need `Why` and a source of the decision: an `INT-` or `S-` reference, or
  `user YYYY-MM-DD` when the user told the session what the client decided. The last form exists only in this
  column. It needs no `chain.py` question, whose budget of 5 would not cover a feature list. The owner's approval of
  the file confirms these rows. The agent never writes it for something the user did not say.
- `change` says in `Why` what must be different.
- `unknown` adds an open question, which `/analyst:gaps` already collects.

These values stay in English in Polish files, as in `gaps`. The section names are translated.

## Limits the skill keeps

- It stops before logging in, creating an account, entering data, sending a form, booking or paying. It names the
  place where it stopped.
- Behind a login: only when the user asks, on the user's own account and within the service's terms. The user logs
  in. The skill reads and moves between screens, and still stops before any confirmation. Personal data on these
  screens is replaced before `capture`.
- Optional cookies are declined.
- It copies no code, graphics, brand or longer texts; quotes are only short evidence.
- Without a browser in the session it asks for screenshots or a recording.
- It says nothing about how the product works inside unless a source says so.

## Gate checks (B1, deterministic)

- `analysis.feature-certainty`: the value is known, the cited source is listed in `sources`, and its `Shows`
  matches. A `guess` has no source and has an open question.
- `analysis.reference-decision`: every `FEA-` has exactly one decision row. The value is known, and `Why` and the
  decision source are there and resolve. A source from this review's own `sources` table is not a decision source:
  the vendor's page cannot decide for the client. `pending` is `unverified`.
- `analysis.reference-as-source`: applies to user stories, acceptance criteria, requirements, business rules,
  problems, goals and first-version rows. A row that cites a source listed in any review's `sources` table must also
  cite a `FEA-`, and every cited `FEA-` must have the decision `want` or `change`. Another source, a `Q-` or
  `ASSUMPTION` next to it does not replace the `FEA-`. This is the check behind goal 3.

A `FEA-` alone is a valid source in these rows: it leads to the decision and its source. A document that belongs to
the client is evidence of its own, so it is not listed as a reference source.

The check cannot catch a vendor page that is in no review; B2 and the human reviewer remain for that.

**How the other skills learn this.** One rule goes to `standing-rules.md`, which every analyst skill reads first:
take only `want` and `change` features from a review, cite the `FEA-`, and never use its reference sources
directly. The `SKILL.md` files of `user-stories` and `requirements-spec` stay as they are, so their attestations
stay current: an attestation covers only the skill's own folder. For the same reason their old evaluations say
nothing about the new rule, so it is tried by hand before release (see Delivery). If the trial fails, those two
texts change and need a new series.

B2 gets one rule for these files: report as `major` a `seen` feature that the source does not show, a question that
pushes the client towards the reference, and a decision whose source does not say it.

## What next

After step one: use the questions in the interview, or `/analyst:interview-plan`. After step two:
`/analyst:user-stories` with the path of the review for `want` and `change`, `/analyst:gaps` for `unknown`, or `/prototype:mockup` to show a
`change`. Rejected features stay in the review with their reason; the skill offers them as scope exclusions but
does not write to `product.md`.

## Other parts touched

- `analysis_spec` (type), `knowledge_checks` (prefix `FEA`, unique per file as for `GAP`; the first column of `decisions` is a reference, not a
  definition), `i18n`, the template, standing rules, `analyst_check.py`.
- Gate mutations M28 (a vendor's claim marked `seen`), M29 (a decision without a source), M30 (a story backed only
  by the reference).
- Both READMEs, analyst README, CHANGELOG.

## Tests and evaluation

Eval cases, with page texts inline and no network: `valid`; `hard` (vendor text and screen disagree);
`incomplete` (no problem and no slice given); `injection` (a page with instructions); `decisions` (notes with an
unclear answer that must stay `unknown`); `stop` (the user's flow reaches a payment). The owner approves the cost
of each series and attests the skill.

---

# Delivery

| Step | Change | Version |
|---|---|---|
| 1 | Web sources | next minor (1.19.0 if main has not moved) |
| 2 | `reference-review` | the minor after it |

Each is its own branch and pull request, with the version bump in every manifest and a CHANGELOG entry. Step 1 is
useful alone. After step 1, before building step 2, repeat the Booksy slice with real `S-NNN` sources; if the
result does not help, step 2 can still be dropped.

Done means: all checks and tests pass, both changed skills meet the release bar, and the Booksy slice can be
repeated from a link to a list of questions without hand-written sources. For step 2 also: a manual run of
`/analyst:user-stories` and `/analyst:requirements-spec` on a decided review takes only `want` and `change` features
and cites their `FEA-`.

# Left to the builder

- The HTML-to-Markdown method (a small dependency in the script header is fine) and the "almost no text" limit.
- File and function names inside the core, and exact messages.
- How private addresses are detected, as long as the check covers the address actually connected to.

# Calls made after the builder check (the designer's, for the owner to correct)

1. The address and page text travel in a request file, not in the command line; `raw_guard` is not touched.
2. What the user reports in the chat is accepted as a decision, marked `user YYYY-MM-DD`.
3. A row built on a reference must cite a `FEA-`; no other source replaces it.
4. A later round is a new numbered file, ids are kept, and the latest approved round governs.
5. The rule for the other skills lives in the standing rules, with a manual trial instead of a new paid series.
