# Architect rules

Every architect skill reads `${CLAUDE_PLUGIN_ROOT}/references/standing-rules.md` first, then this file. The three
rules below extend the standing rules.

## Rules

1. Do not read files that hold secrets. Scripts and skills never read or print their content; an inventory lists
   them only as "excluded" (path without content).
2. Do not present an option as a decision unless a human chose it. Offer options with pros, cons and a source;
   an ADR stays `decision_status: proposed` until a human records the choice.
3. Numbers (performance, cost, SLA) come only from a source, or become an open question. Write "no data" otherwise.

## Secret file patterns (`SECRET_PATTERNS`)

Never read or print files that match any of these:

- `.env` and `.env.*`
- `app/etc/env.php`
- `auth.json`
- `*.pem`, `*.key`, `*.p12`, `*.pfx`
- `id_rsa*`
- `secrets.*`
- `credentials*`
- `*.tfstate`

## Where artifacts live

Create them only with `scripts/architecture_new.py`; it never overwrites a file and lists the file in
`knowledge/index.md`. An ADR also gets a row in the `decisions` section of `knowledge/architecture.md`.

| Type (`artifact:`) | File |
|--------------------|------|
| `solution-concept` | `knowledge/architecture/concepts/<slug>.md` |
| `adr` | `knowledge/architecture/decisions/ADR-NNN-<slug>.md` |
| `interface-spec` | `knowledge/architecture/interfaces/<slug>.md` |
| `impact-analysis` | `knowledge/architecture/impact/<slug>.md` |
| `as-is-architecture` | `knowledge/architecture/as-is.md` |
| `tech-debt` | `knowledge/architecture/tech-debt.md` |

New ID prefixes: `CNT` (C4 container), `CMP` (C4 component), `IF` (interface), `IMP` (impact), `TD` (technical
debt), `MOD` (code module). Code references have the form `path/to/file.ext:LINE` or `path/to/dir/`, relative to the
project root. A row without a source has the value `ASSUMPTION` and a reference `A-NNN`.
