---
name: init
description: Zavisha (Zawisza) workshop. Initialise a project for the Zavisha workflow - diagnose it, agree a configuration with at most 5 questions, explain install scopes, then write the scaffold on a feature branch after a preview. Use when the user runs /zavisha:init or asks to set up Zavisha in a project. Do not use to change an already initialised project's config by hand, to merge to main, or to approve knowledge artifacts.
---

# Initialise a project

Set up `.zavisha/`, the knowledge scaffold and the plugin hooks in the current project.
Nothing is written until the user has seen a preview and agreed. Never write on `main`/`master`,
and never overwrite user content: the scripts only touch the block between
`<!-- zavisha:begin -->` and `<!-- zavisha:end -->` (Markdown) or merge keys (JSON).

Talk to the user in the language they write in; when they have written nothing yet (a bare
`/zavisha:init`) or it is unclear, use English. This covers your messages, the task list, the questions
and their options. Commands, file names, config keys and values stay in English in every language.

All commands use the resolved plugin path (`${CLAUDE_PLUGIN_ROOT}`; print the real path, never the
unresolved variable) and run from the project root:

```
uv run --script "${CLAUDE_PLUGIN_ROOT}/scripts/<name>.py" ...
```

## Steps

1. **Diagnose.** Run `diagnose.py` (read-only) and show the report as it is.
2. **Propose a full configuration** in one block, so the user can accept it with a single "ok":
   - profile (`work_model`): AI-Native (`ai-native`) by default; AI-First (`ai-first`) or AI-Assist
     (`ai-assist`) for work inside a company (AI-Assist asks questions and keeps subagents off, with a phased
     flow);
   - spec engine: `openspec`. Offer `speckit` when the report shows `.specify/` and no `openspec/`. When both
     directories exist, propose leaving both untouched and ask which engine to use (never both together);
   - judge model: `claude` by default. Run `uv run --script "${CLAUDE_PLUGIN_ROOT}/scripts/models.py" detect`
     (read-only): when it reports a running Ollama, offer `ollama` as the judge, run `models.py recommend` and
     propose its model as `models.local: ollama:<model>` (if the model is not pulled, show the `hint` command
     for the user to run; never pull it yourself). With `claude` alone, say honestly that independence is
     lower: the judge is the same model family as the author. `codex` is planned in plan 06; do not offer it;
     privacy: `level: rules`, `mode: ask`; publish target: `none`.
3. **Ask at most 5 questions** (hard cap), each with a default the user can accept. Order:
   1. language, always, first, as one question: the conversation language (`conversation_language`) and
      the content language (`language`, knowledge files and specifications). Default for both: the language
      the user writes in, English when unclear; offer "same as the conversation" first and "English content"
      second. Any language code is allowed. Say whether the content language has full support (`en`, `pl`:
      translated headings and terms, vague-word check) or basic support (any other code: content in that
      language, headings and terms in English, vague-word check reported as unverified). Write
      `conversation_language` as a code (for example `pl`), or `auto` when the user wants it to follow
      whatever language they write in;
   2. profile, only when the report does not make it obvious (personal project vs work in a company). Show
      the profiles to the user by their names `AI-Native`, `AI-First` and `AI-Assist` (option labels too);
      write the config values in lower case (`ai-native`, `ai-first`, `ai-assist`);
   3. then let the profile's `question_mode` decide: `ask` (`ai-assist`) asks privacy and publish target one by
      one and states the judge model (`claude`, or `ollama` when detected, see step 2); `defaults`
      (`ai-native`, `ai-first`) just shows those defaults for a yes/no.
   Ask about `publish_language` only when the publish target is not `none` (default: the content
   language). Never change a language the user chose without asking. Do not ask what the report already
   answers.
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
     conversation_language: auto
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

     Allowed values: `language`, `publish_language`: a language code such as `en`, `pl`, `de` or `pt-BR`;
     `conversation_language`: `auto` or a language code; `work_model` ai-native|ai-first|ai-assist; `question_mode` ask|defaults;
     `spec_engine` openspec|speckit (offer `speckit` only as described in step 2); `privacy.level` off|rules|full (write it quoted, `level: "off"`: a bare `off` is accepted as `false`); `privacy.mode` ask|always|never;
     optional `privacy.dictionary` with string lists `allow_terms`, `allow_persons`, `persons`;
     `gates.judge_model` claude|ollama (`ollama` needs `models.local: ollama:<model>`; `codex` is planned in
     plan 06: do not offer it); keep `models.sensitive_tasks` at its default `cloud` unless the user says the
     project is sensitive: then `local` requires `gates.judge_model: ollama` and a localhost or `https://`
     `models.ollama_host` (with `claude` every B2 review would be `unverified`);
     `publish.target` none|clickup|jira. For `ai-assist` use
     `question_mode: ask` and `models.subagents: false`.
   - Preview: `init_apply.py --config <answers.yml>`. Show the table and the "Languages" lines under it
     (support level of each language). Exit code 2 means either an `error`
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
- Talk in the user's language, English when unclear; never start in another language on your own.
- Never promise full support for a language other than `en` or `pl`: say it is basic support.
