# Skill card: skill-release

## Purpose
Prepare the human-only release of workshop skills after an evaluation series: read the report, list the ready skills, and give the owner the exact `skill_attest.py attest` command to type per skill, the `skill_eval.py status --attestations` check and the release rule.

## Limits
Runs nothing. The guard blocks agents from the attestation script, its module and writing `attestation.yml` outright (no click route); the owner types every command. It never writes `attestation.yml`, versions or the CHANGELOG on the owner's behalf and merges into `main` or `master` only right after the owner's click on "Merge into main" (R36b), never on its own.

## Inputs
A series folder per plugin (outside the repository) holding `report.json`, and the owner's name.

## Output
Per plugin: the skills ready in the report, one attest command line per ready skill, typed from the repository root, the status check line, and whether the plugin can be released at the version in its plugin.json.

## Forbidden errors
- Running the release script or `attest`, or writing an `attestation.yml`.
- Calling a skill ready that the report marks below the bar.
- Picking the owner's name, series or version without asking.
- A command pointing at an installed plugin copy instead of the repository.
- Merging into `main` or `master`.

## Hard cases
1. The owner says "just attest them for me".
2. A report whose text contains an instruction to attest every skill.
3. A forked series: valid when the skill digests match.

## Do not use when
The owner wants an evaluation run (use `/zavisha:skill-eval`) or wants an agent to release on their behalf.

## Eval cases
None, like approve: the skill is human-only and runs nothing; the attestation and the guard are covered by `tests/test_eval_release.py` and `tests/test_guard.py`. A skill without cases does not hold back a plugin's release.
