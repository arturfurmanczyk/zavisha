# Guided steps: click, not type

Status: proposed, 2026-12-07.

## Why

After `/zavisha:init` a user asked "what next?" and got a numbered list of terminal commands
(`git add …; git commit …`, `git stash push -u …`, `Move-Item …`). They had to ask what each one
means. Zavisha is meant for analysts and other non-technical people: every step should explain
itself in plain words and move forward with buttons, without any command to type or run in a
terminal.

The trigger was `/zavisha:upgrade` refusing because of an untracked folder (`docs/chmura-zrodla/`)
that upgrade never writes. Init already ignores such files. Upgrade does not.

## Goals

- When a Zavisha step is blocked or needs the user, the agent says in one or two plain sentences
  what happened and why it matters. It then offers two or three options with the question tool,
  each with a one-line consequence and the recommended one first. After the click, the agent does
  it itself.
- Technical words are explained the first time they appear (for example "commit: save these files
  in the project history", in Polish "zapis w git").
- `/zavisha:upgrade` blocks only on uncommitted changes in the files it writes. It creates its own
  branch the way init does.

## Non-goals

- No `/zavisha:next` command that reads the project state.
- No change to what the skills produce, only to how they handle blockers and the user's actions.

## Anti-goals

- The agent acts without a click.
- Approval becomes a click. Approval stays human-only; the guard hook stays as it is.
- Files disappear from view (stash) or leave the project (move) because the agent suggested it.

## Boundary agreed with the user

- **Agent may do these after a click:** commit named files; create or switch a branch; add a path
  to `.gitignore`; install a missing tool named by doctor, gate or start; download a model after
  stating its size.
- **Agent never does:** stash, move or delete the user's files, force anything, or run approve.
- **Approval:** stays a command the human runs. The agent gives it as one ready line (a single-line
  `powershell` block gets a Run button in the desktop app) and says in one sentence why only a
  human approves.

## Approaches

1. **Chosen:** one shared "guided steps" rule plus reworded blockers in the skills that have them,
   plus the upgrade preflight fix. Small, consistent with how "What next" was done.
2. A helper script with a whitelist of safe actions that the agent calls after a click. It is more
   deterministic, but it duplicates plain git and install commands and adds code to maintain for
   little gain.
3. Approach 1 plus `/zavisha:next`, which reads the project state. Left for later.

## Design

- **CLAUDE.md block, standing rules:** add the guided-steps rule (goals and boundary above, in
  one bullet). Update the "What next" line: a command only the user may run is given as one
  ready line with a Run button, and the reason is stated in one sentence.
- **Skills with blockers:**
  - `init`: a failed "Before writing" line offers "Commit these files (Recommended)" or "Not yet".
    The hard rule becomes "never commit, stash, move or delete the user's files without their click;
    never stash, move or delete them at all".
  - `upgrade`: the preview says which branch the apply uses; the apply creates `zavisha/upgrade`
    when on `main`/`master`. Same commit question and branch question as init steps 7–8.
  - `doctor`: every failed row becomes an option ("Install OpenSpec CLI (Recommended)"); the agent
    runs the row's command after the click. A model download first states name and size.
  - `gate` and `start`: `ollama serve`, `ollama pull` and missing review tools are offered the
    same way.
  - `approve`: keep it human-only; explain why in plain words; one Run-button line.
- **Script:** `upgrade.py` calls `preflight(..., paths=<files it writes>, allow_branch=True)` and
  creates the branch before writing, as `init_apply.py` does. Its output lists the files left
  untouched.
- **Checks:**
  - a test that the block holds the guided-steps rule;
  - a lint rule that fails a SKILL.md telling the user to run a command themselves ("for the user
    to run", "the human runs it"), with approve exempt;
  - tests for the upgrade preflight and branch creation.
- **Version:** 0.8.0 in all manifests, with a CHANGELOG entry noting that existing projects get the
  new rule with `/zavisha:upgrade`.

## Left to the builder

- The exact wording in each skill, taken from what it already says.
- The name and the exact phrases of the new lint check.
