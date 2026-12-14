# architect

Architecture skills: as-is architecture, tech debt, solution concept, decisions (ADR), interface specifications and impact analysis.

Version 0.5.0. Every skill writes a draft under `knowledge/architecture/`; a human approves (`/zavisha:gate`, then the `approve` command run by you).

## Skills

| Skill | Writes |
| --- | --- |
| `/architect:as-is-architecture` | `knowledge/architecture/as-is.md`: systems, modules, integrations, data stores, risks (`as_is_inventory.py` scans the repository, read-only, skipping secret files) |
| `/architect:tech-debt` | `knowledge/architecture/tech-debt.md`: a register with impact, effort, priority and a code reference as evidence |
| `/architect:solution-concept` | `knowledge/architecture/concepts/<slug>.md`: context, containers, components, actors and relations, a container diagram the check draws from its tables, quality attributes, risks |
| `/architect:adr` | `knowledge/architecture/decisions/ADR-NNN-<slug>.md`: context, options, decision, consequences |
| `/architect:interface-spec` | `knowledge/architecture/interfaces/<slug>.md`: contract, errors, security |
| `/architect:impact-analysis` | `knowledge/architecture/impact/<slug>.md`: affected systems and interfaces, data, risks, tests |

## Chain

as-is-architecture, tech-debt, solution-concept, adr, interface-spec, impact-analysis, then `/zavisha:gate` and `approve`. Each skill reads the previous drafts and approved knowledge only; a claim cites its source or is marked `ASSUMPTION`, and a number that no source gives is never invented. Questions go through the plugin's own copy of `chain.py` (shared budget of 5, each with a default); no other plugin is needed for it.

## Scripts

- `architecture_new.py`: creates an artifact from its template and adds it to `knowledge/index.md`.
- `architect_check.py`: runs the architecture checks (exit 0 ok, 1 failed, 2 unverified or error).
- `as_is_inventory.py`: read-only inventory of the repository for the as-is skill.

See the repository `docs/development.md` (Architecture artifacts) for the checks and ID prefixes.
