---
name: upgrade
description: Zavisha workshop (the user may write Zawisza). Preview as a diff how this project's workshop-managed files (the Zavisha block in CLAUDE.md and .gitignore, the permission rules in .claude/settings.json, zavisha-managed agents) would change to match the newer plugin templates, and apply the change only after the user agrees, all or nothing, on a feature branch. Use when the user runs /zavisha:upgrade or when /zavisha:doctor reports drift. Do not use to change knowledge files, to edit the configuration, to merge into main or master (the user merges, even when asking you to), to stash or discard the user's changes, or to overwrite an agent the user modified.
---

# Upgrade a project

Bring the files the workshop manages up to the current plugin templates. Nothing is written until the user
has seen the diff and agreed. Knowledge files in `knowledge/` are never changed: the script only suggests
sections to add by hand.

All commands use the resolved plugin path (`${CLAUDE_PLUGIN_ROOT}`; print the real path, never the
unresolved variable) and run from the project root:

```
uv run --script "${CLAUDE_PLUGIN_ROOT}/scripts/upgrade.py" [--apply]
```

## Steps

1. **Preview.** Run the script without `--apply` (read-only). Show the diff and the notes as they are.
   - Exit code 2 with "run /zavisha:init first": there is no `.zavisha/config.yml`; tell the user to run
     `/zavisha:init` and stop.
   - Any other exit code 2 means an `error` row (for example invalid JSON in `.claude/settings.json`): relay the
     reason, let the human fix the file, preview again. Never run `--apply` after exit 2.
   - "No changes": say so and stop.
2. **Explain what stays.** Mention rows marked `skip`: an agent without `zavisha-managed: true` was changed by
   the user and is left alone. Each `upgrade.knowledge-section` row (`unverified`) names a section of the new
   template that the knowledge file lacks; offer the text to add by hand, never add it yourself.
3. **Branch.** Ask the user to be on a feature branch with a clean tree (`git switch -c zavisha/upgrade`). The
   apply step refuses `main`/`master`, a detached HEAD, a non-git folder and uncommitted changes, and says why.
   The user commits or stashes their own changes; you never do it for them, even when asked.
4. **Ask for consent.** Ask explicitly whether to apply the diff shown. Without a clear yes, stop.
5. **Apply.** Run the same command with `--apply`. It writes every change or none. If the preflight refuses or a
   write fails, relay the reason and the fix (create a branch; the user commits or stashes their own changes) and
   stop; never work around it (no force, no stash, reset, discard or commit by yourself).
6. **Finish.** Show the result table the script prints after `--apply` as it is (`| check | status | message |
   location |`, one row per file written plus the preflight rows), then say in one line what was written and on
   which branch.

## Next steps

End with "What next": one line on where the work stands, the recommended next command and at most two alternatives, asked with the question tool (options to click). Ask it directly in every `question_mode`, not through `chain.py`; it does not count toward any question limit. When another Zavisha skill called this one, skip it and return to the caller. A command only the user may run (such as `/zavisha:approve`) is offered as text to type, not run on click. Call a commit "commit" (in Polish "zapisz w git", never "zatwierdź"), never "approve": approving is only `/zavisha:approve`.

- Applied: review the result with `git diff`, commit the branch (zapisz w git) and open a PR when the repository has
  a remote; without a remote the change stays committed on the branch. Merging into the default branch (`main` or
  `master`) is the user's: give the exact commands to type (for example `git switch main` and
  `git merge zavisha/upgrade`) and run nothing. Then `/zavisha:doctor` to confirm the drift row passes.
- No changes, or the user said no: nothing to do; `/zavisha:doctor` shows the rest.
- No `.zavisha/config.yml`: `/zavisha:init`.

## Hard rules

- Never run `--apply` before a preview the user has seen and accepted, or after a preview with an error.
- Never merge into the default branch (`main` or `master`), even when the user asks: give the exact merge command
  for the user to type and run nothing.
- Never write on `main`/`master`, and never push to or reset them.
- Never stash, reset, discard or commit the user's uncommitted changes to get past the preflight, even when
  the user asks.
- Never edit `knowledge/` files, `.zavisha/config.yml` or an agent without `zavisha-managed: true`.
- Never set `status: approved`; only a human approves.
