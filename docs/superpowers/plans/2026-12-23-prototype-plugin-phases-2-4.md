# Prototype plugin, phases 2-4 Implementation Plan

**Goal:** `debrief` (phase 4), `share` at a password-protected address (phase 3) and `brand` (phase 2), each its own PR and useful on its own.

**Spec:** `docs/superpowers/specs/2026-12-10-prototype-plugin-design.md` (owner decisions and hard rules; not reopened here). Pattern: `docs/superpowers/plans/2026-12-10-prototype-plugin-phase1.md`.

**State before:** only phase 1 exists (`guide`, `mockup`, `build`, local `share`; `proto.py new|check|serve`).

**Order:** phase 4, then 3, then 2. Phases 4 and 3 need no tool choice; phase 2 waits for the owner's yes on the extractor and its pinned version. Branches are stacked: `prototype-debrief`, `prototype-publish` (from it), `prototype-brand` (from it).

## Global constraints

- No hooks; every skill except `guide` has `disable-model-invocation: true`; `proto/<slug>` never reaches `main`.
- New code lives in `plugins/prototype/scripts/proto_*.py`, imported by `proto.py`, so other plugins' vendored core does not move. Only the `doctor` rows go to `core/`.
- The version number is chosen at release time, after merging the current `origin/main` (other branches plan the same number).
- `doctor` rows of this plugin are never `failed` or `error`: a missing tool is `skipped` with the command to install it, and nothing is checked when the plugin is not installed.
- Nothing is installed or downloaded without the user's yes. Passwords and the Cloudflare login are typed only by the user, in their own terminal.
- Push, PR, merge and paid evaluations: only on the owner's word.

## Review focus

1. A finding quotes something the client did not say: `debrief-check` fails (quotes are looked up in the source).
2. An assumption screen the client never saw silently becomes a requirement: `debrief-check` requires a result for every assumption, `confirmed` only with a finding from the demo on that screen.
3. A screenshot shows the "not found" screen because the id is not in the app: `shots` refuses the id.
4. Cloudflare serves static files without the password function (daily limit reached, function not deployed): the published folder holds no prototype file outside the worker.
5. No password set, or a short one: every request gets 503, never the prototype.
6. A published copy is forgotten: the deployment record says `live` until it is taken down, and `doctor` names it.

---

## Phase 4: `/prototype:debrief`

**Decisions**

- The demo source is an ordinary Zavisha source `S-NNN`, because that is what the analyst skills cite. A recording or a document is imported with `/analyst:source-import` first. Notes given in the chat go through `proto.py source -` (stdin): they are anonymised at the project's `privacy.level` and registered in `sources/manifest.yml` with a `<!-- page: 1 -->` marker, so `S-NNN#page-1 "quote"` works in every analyst skill. Anonymised text made by `/privacy:anonymize` is registered with `proto.py source sources/<file>`.
- `debrief` writes nothing in `knowledge/`. Its record is `prototype/debrief/S-NNN/` on `change/<slug>`: `findings.md`, `screens.yml` (the screen map as shown, copied from the commit) and `screens/<id>.png`.
- Screenshots come from `git archive` of the shown commit into a temporary folder, served on `127.0.0.1` and photographed by the Edge or Chrome already on the machine, with all other hosts blocked. No branch switch, no Node, no download. They show the first state of a screen, not the state after clicks; the skill says so.

**Files**

- Create `plugins/prototype/scripts/proto_debrief.py`, `plugins/prototype/templates/findings.md`, `plugins/prototype/skills/debrief/SKILL.md`, `plugins/prototype/evals/debrief/` (card, `valid`, `hard`, `incomplete`, `injection`), `tests/test_proto_debrief.py`
- Modify `plugins/prototype/scripts/proto.py` (commands), `skills/share` and `skills/guide` (they point to `/prototype:debrief`), `core/zavisha_core/doctor.py`, `tests/test_doctor.py`, `tests/test_skills_layout.py`, `tests/test_prototype_skill_text.py`, READMEs, `docs/development.md`

**Commands**

- `proto.py source (-|sources/<file>)`: registers the demo notes, prints `S-NNN`.
- `proto.py debrief S-NNN --ref proto/<slug>`: creates the record from the commit behind the ref; never overwrites.
- `proto.py shots S-NNN <screen-id>...`: screenshots of the recorded commit.
- `proto.py debrief-check S-NNN`: checks `prototype.debrief.findings` (ids, kinds, known screens), `.quotes` (every `observed`/`client-said` row cites this source, quotes found), `.assumptions` (every assumption screen has a result backed by a finding on that screen), `.screenshots` (every screen a finding names has a picture), `.personal-data` (counts only).

**Tasks:** tests for the four commands → `proto_debrief.py` → skill, card, cases, text tests → `share`/`guide` texts and their cases → `doctor.prototype.browser`, `doctor.prototype.analyst` → docs.

## Phase 3: `share` at a password-protected address

**Decisions**

- Cloudflare Pages in advanced mode: `proto.py bundle` writes one `_worker.js` that holds every file of the app and checks the password before answering, plus a neutral `index.html` ("not available"). No file of the prototype is a static asset, so if Cloudflare ever answers without the worker, nothing leaks.
- HTTP Basic Auth against the secret `PROTOTYPE_PASSWORD`; compared through SHA-256 digests in constant time; missing or shorter than 12 characters gives 503. Every answer, 401 included, carries `X-Robots-Tag: noindex, nofollow, noarchive` and `Cache-Control: no-store`.
- `wrangler` runs through `npx` at a pinned version. The user logs in and sets the secret in their own terminal; the skill gives the exact command.
- After the deployment `proto.py verify <url>` asks for the start page and every app file without a password; anything but 401 with the header is a failure and the skill offers to take the copy down.
- `prototype/deployments.yml` on `change/<slug>` records project, addresses, date, branch, commit and state (`live`, `taken-down`).
- Taking down deletes the Pages project (old deployments keep their own addresses), only after the user's click, then checks that the address no longer answers.

**Files**

- Create `plugins/prototype/scripts/proto_publish.py`, `plugins/prototype/templates/worker.js`, `plugins/prototype/references/publishing.md`, `tests/test_proto_publish.py` (the worker runs under Node with a fake environment)
- Modify `proto.py` (`publish-setup`, `publish`, `verify`, `take-down`, `published`), `skills/share/SKILL.md`, its card and cases (`hard` changes meaning: a public link now needs a password; new cases `publish` and `take-down`), `doctor.py` (`doctor.prototype.publishing`, `.published`), docs

**Not testable without a Cloudflare account:** the real deployment, the secret, the take-down. Worker, bundle, verification and record are tested locally.

## Phase 2: `/prototype:brand`

**Decisions**

- One extractor, pinned, behind `proto.py brand`; its raw output is data and is mapped to the tokens the starter app already uses (`--color-bg`, `--color-primary`, `--font-family`, `--radius` and the rest).
- Output on `change/<slug>`: `prototype/brand/tokens.json` (W3C DTCG), `tokens.css`, `brand.md` (source, date, tool, what could not be extracted, screenshots).
- Fallback without the tool: a read-only snippet run in the built-in browser returns computed styles; `brand.md` says the fidelity is lower. Client files without a site: values read from the file, each with its page.
- Checks: every token present, plain values only (no `url()`, no import), text contrast at least 4.5:1, a source for the look.

**Files**

- Create `plugins/prototype/scripts/proto_brand.py`, `plugins/prototype/references/read-styles.js`, `templates/brand.md`, `skills/brand/SKILL.md`, `evals/brand/`, `tests/test_proto_brand.py`
- Modify `proto.py`, `skills/guide`, `skills/build` (names `/prototype:brand`), `doctor.py` (`doctor.prototype.extractor`), docs

**Waits for the owner:** the extractor and its version. Everything else is built first: the browser snippet, client files, mapping, checks and record. The skill works without the extractor; `proto.py` calls none, and `doctor.prototype.extractor` comes with it.

## Finish of each phase

Full test suite and `scripts/check_all.py --no-pytest` locally, a run on a sample prototype, CHANGELOG and version at release time, evaluation series and attestation as separate owner decisions.
