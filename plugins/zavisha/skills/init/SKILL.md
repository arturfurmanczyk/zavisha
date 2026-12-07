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
   - spec engine: `openspec`. Offer `speckit` when the report shows `.specify/` and no `openspec/`. When both
     directories exist, propose leaving both untouched and ask which engine to use (never both together);
   - judge model: order of proposals is `codex` (when present), then `ollama` (when running), then `claude`.
     When the diagnosis report shows `codex: true`, propose `codex` as the judge, because it is another model
     family from the author and gives the most independent review; it uses the user's own Codex login
     (`codex login`, never asked for or stored by Zavisha). `codex` is
     not proposed when `sensitive_tasks` is `local` (it sends material to OpenAI). Otherwise `claude` is the default. Run `uv run --script "${CLAUDE_PLUGIN_ROOT}/scripts/models.py" detect`
     (read-only): when it reports a running Ollama, offer `ollama` as the judge, run `models.py recommend` and
     propose its model as `models.local: ollama:<model>` (if the model is not pulled, show the `hint` command
     for the user to run; never pull it yourself). With `claude` alone, say honestly that independence is
     lower: the judge is the same model family as the author;
     privacy: `level: rules`, `mode: ask`; publish target: `none`.
3. **Ask at most 5 questions** (hard cap), each with a default the user can accept. Order:
   1. content language, always, first: `en` (default) or `pl` only;
   2. profile, only when the report does not make it obvious (personal project vs work in a company);
   3. then let the profile's `question_mode` decide: `ask` (`ai-assist`) asks privacy and publish target one by
      one and states the judge model (`codex` or `ollama` when detected, else `claude`, see step 2); `defaults`
      (`ai-native`, `ai-first`) just shows those defaults for a yes/no.
   If the user wants another language, say it is not available yet and ask them to confirm `en`; never
   switch silently. Do not ask what the report already answers.
4. **Explain the install scope** and give the ready command; run nothing here. Run in the project directory,
   one line per plugin the user wants (`zavisha`, `analyst`, `architect`, `publish`, `privacy`):
   - all my projects: `claude plugin install <plugin>@zavisha` (scope `user`, the default);
   - this project, for the whole team (committed in `.claude/settings.json`):
     `claude plugin install <plugin>@zavisha --scope project`;
   - this project, only me: `claude plugin install <plugin>@zavisha --scope local`.
   Alternative: `install.ps1 -Scope project|local -ProjectDir "<project path>"` from
   `<path to Zavisha checkout>/scripts/`.
5. **Branch, preview, apply.**
   - Ask the user to create the branch: `git switch -c zavisha/init` (the apply step refuses `main`/`master`,
     detached HEAD, non-git folders and any uncommitted or untracked file, and says why).
   - Write the answers as YAML (the nested shape of `.zavisha/config.yml`) to a file **outside the project**,
     for example in the system temp dir. A file inside the project would count as an untracked file and block
     the apply. The schema allows no unknown keys: any other key fails validation. Example (profile
     `ai-native`; the profile keys come from the chosen profile, the rest from the interview):

     ```yaml
     language: en
     work_model: ai-native
     question_mode: defaults
     spec_engine: openspec
     privacy:
       level: "rules"
       mode: ask
     gates:
       judge_model: claude
       path_default: short
     publish:
       target: none
     models:
       subagents: true
       tiers:
         explore: sonnet
         specify: opus
         build: sonnet
         build_mechanical: haiku
         review_task: sonnet
         review_final: opus
     ```

     Allowed values: `work_model` ai-native|ai-first|ai-assist; `question_mode` ask|defaults;
     `spec_engine` openspec|speckit (offer `speckit` only as described in step 2); `privacy.level` off|rules|full (write it quoted, `level: "off"`: a bare `off` is accepted as `false`); `privacy.mode` ask|always|never;
     optional `privacy.dictionary` with string lists `allow_terms`, `allow_persons`, `persons`;
     `gates.judge_model` claude|codex|ollama (`ollama` needs `models.local: ollama:<model>`; `codex` needs the Codex
     CLI signed in and optionally `models.codex_model`, and is not allowed with `sensitive_tasks: local`); keep `models.sensitive_tasks` at its default `cloud` unless the user says the
     project is sensitive: then `local` requires `gates.judge_model: ollama` and a localhost or `https://`
     `models.ollama_host` (with `claude` every B2 review would be `unverified`);
     `publish.target` none|clickup|jira. For `ai-assist` use
     `question_mode: ask` and `models.subagents: false`.
   - Preview: `init_apply.py --config <answers.yml>`. Show the table. Exit code 2 means either an `error`
     change in the plan (show the error and stop) or an invalid answers file (the message names the bad
     key: fix the answers and preview again). Never run `--apply` after exit 2.
   - After the user agrees, run the same command with `--apply`. If it is refused by the preflight (on
     `main`/`master`, uncommitted or untracked files, not a git repo) or fails for any other reason, relay the
     reason and the fix to the user (create a branch, commit or stash) and stop. Never work around it
     (no force, no `git stash` or commit by yourself, no moving the answers file into the project).
   - Delete the temporary answers file afterwards.
6. **Optional knowledge recovery.** Offer to reconstruct what the project already knows as `status: draft` notes
   with evidence (file paths, commit hashes), using the existing knowledge templates; skip this if there is
   no template for it. Only drafts: the human approves each one with `/zavisha:approve`.
7. **Finish** by telling the user to review and commit the branch and open a PR for review.
   Never merge to `main`, and never set `status: approved`.

## Hard rules

- At most 5 questions; every question has a default; the language question is always asked.
- Never run `--apply` before a preview the user has seen and accepted, or after a preview with an error.
- Never write the answers file inside the project, and never run the install commands yourself.
- Never invent a language: only `en` and `pl`.
