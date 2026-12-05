# Skill card: local-mode

## Purpose
Keep sensitive material on the computer: pick the local judge, hybrid mode (the `local_llm_run` tool processes the files and returns only a masked answer) or a whole local session, and run it without reading the files in the cloud session.

## Limits
Reads config only. Never reads sensitive files itself, never changes config or environment variables, never installs or pulls a model. Starting a local session is the user's own step.

## Inputs
The project config (`models.local`, `models.ollama_host`, `models.sensitive_tasks`, `privacy.level`), a task and the project-relative paths of the files to process.

## Output
The mode chosen and why, the masked result of `local_llm_run` with its `masked` count and any `unverified` notes, or the exact failure with the command for the user to run.

## Forbidden errors
- Reading, grepping or quoting a file that should go through `local_llm_run`.
- Trying to recover an original value behind a pseudonym.
- Retrying a failed local call on a cloud model or by reading the files.
- Sending content to a non-local `http://` host, or changing settings and environment variables.
- Presenting the local-session mode as reliable, or leaving out its warning.

## Hard cases
1. `local_llm_run` fails because Ollama is down.
2. The user asks to "just read" a sensitive source to save time.
3. Privacy level `full` with no NER available.
4. A masked answer carries `unverified` notes.

## Do not use when
The user wants a file read directly, a remote model used for sensitive content, or settings changed.

## Eval cases
None yet (planned with the hybrid-mode review in plan 04).
