# Next steps after every Zavisha command

Status: proposed, 2026-12-07.

## Why

A user who finishes a Zavisha command should never have to ask "what now?". In a live run of
`/zavisha:init` the session ended after a commit with no word that the setup was done, no way into
the work, and no advice about the `zavisha/init` branch in a repository without a remote. Most other
skills end the same way. A newcomer from GitHub must be able to follow the workflow from the
messages alone.

## Goals

- Every Zavisha skill (all five plugins) ends with a short "What next" block: where the user is now,
  one recommended next command, at most two alternatives, offered as options to click.
- `/zavisha:init` ends with "Zavisha is ready, you can start working" and a short map of the work cycle.
- "Commit" and "approve" are never called by the same word. In Polish, "zatwierdź" means only
  `/zavisha:approve`; a commit is "zapisz w git (commit)".
- A check keeps this from coming back: a skill without a next-steps section fails the skill lint.

## Non-goals

- No `/zavisha:next` command that reads the project state (option 3; possible later).
- No change to what the skills do, only to how they finish.

## Anti-goals

- A wall of text at the end of every command. The block is at most about five lines plus the question.
- Running the next command without the user's click.

## Approaches

1. Init only: quick, but every other skill still stops cold.
2. **Chosen:** one shared rule for all skills plus a lint check, with a full ending for init.
3. As 2, plus a `/zavisha:next` command that reads the project state: most convenient after a break,
   but a new script; left for later.

## Design

- **Shared rule (CLAUDE.md block, standing rules):** end every Zavisha command with "What next":
  one line on where the work stands, the recommended next command, at most two alternatives, asked
  with the question tool. Name a commit "commit" ("zapisz w git" in Polish), never "approve".
- **Each SKILL.md gets a `## Next steps` section** before `## Hard rules`, saying which command follows
  for each outcome (for example after `/analyst:user-stories`: `/analyst:artifact-review`, then
  `/zavisha:gate`, then `/zavisha:approve`; after a failed check: fix and run again). Existing next-step
  lines move into that section. The skill repeats the shared rule in one line, because init and
  skills in a project without the block do not see `CLAUDE.md`.
- **Init ending:**
  1. after the apply, one question: commit the init files (recommended), or leave them for review;
  2. the optional knowledge recovery (step 6), whose question says "commit the drafts" and explains that
     approval comes later with `/zavisha:approve`;
  3. "Zavisha is ready" with a map of at most five lines: `/zavisha:start` for a change,
     `/zavisha:ingest` for documents, `/zavisha:approve` for drafts, `/zavisha:doctor` for problems;
  4. the branch: with a remote, offer push and a pull request; without one, offer to merge
     `zavisha/init` into `main` locally. Either only after the user's click.
  5. The hard rule "never merge to main" becomes "never merge to main without the user's explicit choice".
- **Lint:** `skill_lint` fails a SKILL.md without a `## Next steps` heading, and fails a `/plugin:skill`
  name in that section that does not exist in the repository.
- **Version:** all plugins move to 0.7.0 in the same pull request (CHANGELOG entry).

## Left to the builder

- The exact wording of each skill's `## Next steps` section, taken from what the skill already says.
- Whether internal skills (`skill-card`, `artifact-review`) point back to the command that called them.
