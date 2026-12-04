---
name: init
description: Zavisha (Zawisza) workshop. Initialise a project for the Zavisha workflow - diagnose it, agree a configuration with at most 5 questions, explain install scopes, then write the scaffold on a feature branch after a preview. Use when the user runs /zavisha:init or asks to set up Zavisha in a project. Do not use to change an already initialised project's config by hand, to merge to main, or to approve knowledge artifacts.
---

# Initialise a project

Set up `.zavisha/`, the knowledge scaffold and the plugin hooks in the current project.
Nothing is written until the user has seen a preview and agreed. Never write on `main`/`master`,
and never overwrite user content: the scripts only touch the block between
`<!-- zavisha:begin -->` and `<!-- zavisha:end -->` (Markdown) or merge keys (JSON).

All commands use the resolved plugin path (`${CLAUDE_PLUGIN_ROOT}`; print the real path, never the
unresolved variable) and run from the project root:

```
uv run --script "${CLAUDE_PLUGIN_ROOT}/scripts/<name>.py" ...
```

## Steps

1. **Diagnose.** Run `diagnose.py` (read-only) and show the report as it is.
2. **Propose a full configuration** in one block, so the user can accept it with a single "ok":
   - profile (`work_model`): `ai-native` by default; `ai-first` or `ai-assist` for work inside a company
     (`ai-assist` asks questions and keeps subagents off, with a phased flow);
   - spec engine: `openspec`. `speckit` arrives in a later plan: if the report shows `.specify/`, propose
     leaving it untouched and postponing the choice;
   - judge model: `claude`; privacy: `level: rules`, `mode: ask`; publish target: `none`.
3. **Ask at most 5 questions**, each with a default the user can accept. Always ask the content language first.
   Offer only `en` or `pl`; if the user wants another language, say it is not available yet and use `en`.
   Further questions (only when the profile's `question_mode` is `ask`, otherwise just show the defaults):
   profile, privacy, judge model, publish target. Do not ask what the report already answers.
4. **Explain the install scope** and give the ready command; run nothing here:
   - all my projects: `scripts/install.ps1` (scope `user`, the default);
   - this project, for the whole team (committed in `.claude/settings.json`):
     `scripts/install.ps1 -Scope project -ProjectDir "<project path>"`;
   - this project, only me: `scripts/install.ps1 -Scope local -ProjectDir "<project path>"`.
5. **Branch, preview, apply.**
   - Ask the user to create the branch: `git switch -c zavisha/init` (the apply step refuses `main`/`master`,
     detached HEAD, non-git folders and any uncommitted or untracked file, and says why).
   - Write the answers as YAML (same shape as `.zavisha/config.yml`, schema-validated) to a file **outside the
     project**, for example in the system temp dir. A file inside the project would count as an untracked
     file and block the apply.
   - Preview: `init_apply.py --config <answers.yml>`. Show the table. Exit code 2 means the plan contains an
     `error` change: show the error and stop; never run `--apply` in that case.
   - After the user agrees, run the same command with `--apply`.
6. **Optional knowledge recovery.** Offer to reconstruct what the project already knows as `draft` notes with
   evidence (file paths, commit hashes). Only drafts: the human approves each one with `/zavisha:approve`.
7. **Finish** by telling the user to review and commit the branch and open a PR for review.
   Never merge to `main`, and never set `status: approved`.

## Hard rules

- At most 5 questions; every question has a default; the language question is always asked.
- Never run `--apply` before a preview the user has seen and accepted, or after a preview with an error.
- Never write the answers file inside the project, and never run the install script yourself.
- Never invent a language: only `en` and `pl`.
