# Plan 04 external dependencies (read-only research)

Read on 2026-12-05. Nothing was installed or downloaded. Each fact names its source.

## Spec Kit
- Latest release of `github/spec-kit`: **v1.4.8**, published 2026-12-04T19:52:36Z (`gh release view --repo github/spec-kit`; https://github.com/github/spec-kit/releases/tag/v1.4.8).
- Install: `uv tool install specify-cli` (README, requires Python 3.11+ and uv). Entry point `specify = specify_cli:main` (pyproject at v1.4.8). Version command: `specify version` (`src/specify_cli/command_version.py`). Pinned install form is documented at https://github.github.io/spec-kit/installation.html (not read in detail; use `uv tool install specify-cli --from git+https://github.com/github/spec-kit.git@v1.4.8` only after the controller verifies it).
- `templates/spec-template.md` at tag v1.4.8 has these headings and formats:
  - `## User Scenarios & Testing *(mandatory)*`
  - `### User Story 1 - [Brief Title] (Priority: P1)` with `**Why this priority**`, `**Independent Test**`, `**Acceptance Scenarios**:`
  - scenario line: `1. **Given** [initial state], **When** [action], **Then** [expected outcome]`
  - `### Edge Cases`
  - `## Requirements *(mandatory)*` then `### Functional Requirements`
  - requirement line: `- **FR-001**: System MUST [specific capability]` (also `Users MUST be able to`); unclear items: `[NEEDS CLARIFICATION: ...]`
  - `### Key Entities *(include if feature involves data)*`, `## Success Criteria *(mandatory)*` with `### Measurable Outcomes` and `- **SC-001**: ...`, `## Assumptions`
- Spec validator in the CLI: **no**. The CLI offers `specify check`-style tool checks and `specify version`; spec quality is done by agent slash commands (`/speckit.analyze`, `/speckit.checklist`, `/speckit.clarify`), not by a deterministic CLI validator. Zavisha must ship its own structural check.
- Note: current README flow lists `/speckit-constitution`, `/speckit-specify`, `/speckit-plan`, `/speckit-tasks`, `/speckit-implement`, `/speckit-converge` (forbidden ones stay forbidden per common.md).

## cc-review
- Identified with good confidence: **https://github.com/rhuss/cc-review** (MIT, v1.10.0 published 2026-11-29, by Roland Huss, "Multi-agent review and triage for PRs and issues"). It matches the brief: `/review --no-fix` ("Skip autonomous fix loop") and `--profile` with presets `quick`, `thorough`, `ci` (`review/config/profiles/*.yml`). Other search hits (vibemafiaclub/mafia-codereview-harness, jasmedia/cc-pr-reviewer) do not have `--no-fix`/profiles.
- Install (Claude Code): `claude plugin marketplace add rhuss/cc-review` is not documented; documented is a local clone: `claude plugin marketplace add /path/to/cc-review` then `claude plugin install cc-review@cc-review-plugin-development`. The marketplace name is `cc-review-plugin-development`; plugin dir is `review/`. No published marketplace entry was found.
- Run: slash command `/review` (also skill `review`); flags include `--pr <n>`, `--spec <path>`, `--profile <quick|thorough|ci>`, `--no-fix`, `--max-rounds <n>`, `--no-external`, `--only <reviewers>`, `--output <path>` (default `./review-findings.md`). It is an interactive plugin, not a standalone CLI; headless use would be `claude -p "/cc-review:review --no-fix --profile quick"` (namespacing unverified).
- Profiles: `quick` = correctness + security reviewers, no command reviewers, 1 fix round, min_confidence 70; `thorough` = all bundled reviewers except gator, min_confidence 80, 5 fix rounds.
- Output: Markdown report `review-findings.md` plus a console table; findings follow `review/core/schemas/finding.schema.json` (JSON schema exists for findings, but the report file is Markdown).
- Requirements (install.md): `jq` 1.6+, mikefarah `yq` 4.18+, `awk`, Python 3.9+, authenticated `gh`. Scripts are bash. **Windows**: not documented as supported; needs Git Bash plus jq and yq. `jq` is **not installed** on this machine (`which jq` fails).
- Recommendation: treat cc-review as optional; when `jq`/`yq` or the plugin is missing, the code-review stage is `skipped` with a note naming the missing tool.

## Ollama
- Installed locally: `ollama version is 0.40.19`; `GET http://localhost:11434/api/version` returns `{"version":"0.40.19"}` (server was running).
- Models present (`ollama list`, read-only): gemma4:12b, pllum-chat, PRIHLOP/PLLuM, SpeakLeash/bielik-11b-v3.0-instruct:Q4_K_M, qwen3.6:27b (+64k variant), qwen3-coder:30b (+64k), gemma4-64k.
- Endpoints: `GET /api/version` verified live; `GET /api/tags` verified live (`{"models":[{"name","model","modified_at","size","digest",...}]}`); `POST /api/chat` from standard Ollama API (not called here, it would load a model).
- Anthropic compatibility: **yes**. Ollama docs (https://docs.ollama.com/api/anthropic-compatibility) describe a subset of the Anthropic Messages API at `/v1/messages`; use `ANTHROPIC_BASE_URL=http://localhost:11434` (no `/v1`), `ANTHROPIC_AUTH_TOKEN=ollama`, `ANTHROPIC_API_KEY=""`. Minimum version: docs page does not state it; Ollama's blog (https://ollama.com/blog/claude-code, 2026-01-16) says **v0.14.0 and later**. Local 0.40.19 satisfies it. An open Claude Code issue (anthropics/claude-code#51239) reports a failure with Ollama 0.21 and Claude Code 2.1.114, so treat compatibility as best effort and verify at runtime.
- Library names for `ollama_models.json` checked against https://ollama.com/library?sort=popular (tags 3b/4b/8b/12b/14b/20b/27b/32b/70b exist for the chosen families).

## GLiNER2
- PyPI package `gliner2`, latest **2.2.0** (uploaded 2026-11-20; previous 2.1.0, 2.0.0). Requires Python >=3.10. Base deps: pydantic, requests, tqdm, urllib3 only. Local inference needs the extra: `pip install "gliner2[local]"` (adds torch>=2.1, transformers 4.43..5.x, peft, safetensors, numpy). Torch is CPU-capable ("CPU first"). PyPI license field empty; repo https://github.com/fastino-ai/GLiNER2.
- Model `fastino/gliner2-privacy-filter-PII-multi`: license **apache-2.0**, 205M params (mdeberta-v3-base encoder, `max_width` 8, span architecture), languages en, fr, es, de, it, pt, nl (Polish is not listed). `model.safetensors` is 1,228,421,964 bytes (about 1228 MB decimal, 1171 MiB); total repo storage 1,245,094,466 bytes. Also `tokenizer.json` 16 MB.
- API (model card):
  ```python
  from gliner2 import GLiNER2
  model = GLiNER2.from_pretrained("fastino/gliner2-privacy-filter-PII-multi")
  result = model.extract_entities(text, ["email", "phone_number", "person"],
      threshold=0.5, include_confidence=True, include_spans=True)
  ```
  Use `GLiNER2.from_pretrained` (span-only) for this checkpoint; `AutoExtractor.from_pretrained` dispatches by architecture. Any subset of the 42 labels may be passed (person, full_name, email, phone_number, address, government_id, passport_number, iban, bank_account, payment_card, ip_address, password, api_key, date_of_birth, ...). The model card's redaction example mistakenly loads `fastino/gliner2-pii-v1`; ignore that.
- Context: `config.json` has `max_len: null` (no fixed limit set); the encoder window applies and `extract_entities(..., max_len=N)` **truncates** to the first N word tokens. For long documents use chunked APIs (README/tutorial 12: `chunk_size` 384-512 whitespace words, overlap 64; `extract_entities_long` exists on the API client). A hard token limit is not stated; plan on chunks of at most 384 words with 64 overlap.
- Recall note from the card: avg span F1 0.477 on SPY, recall oriented; expect false positives and missed Polish-specific IDs (PESEL, NIP) so keep regex checks.

## MCP
- Claude Code docs (https://code.claude.com/docs/en/mcp, plugins-reference): plugin servers live in `.mcp.json` at the plugin root (or inline `mcpServers` in `plugin.json`), top key `mcpServers`:
  ```json
  {"mcpServers": {"name": {"command": "python", "args": ["${CLAUDE_PLUGIN_ROOT}/servers/x.py"], "env": {}}}}
  ```
  `${CLAUDE_PLUGIN_ROOT}` resolves in `command`, `args`, `env` of stdio servers and is also exported to the process. Tool name pattern: `mcp__plugin_<plugin-name>_<server-name>__<tool>`. `claude plugin validate` checks `.mcp.json`.
- Protocol versions: current spec revision is **2026-07-28** (stateless, no `initialize`; per-request `_meta`, `server/discover`). Previous revision **2025-11-25** uses the `initialize` handshake. Claude Code v2 runtime probes stdio servers for 2026-07-28 and falls back to the earlier handshake for others (`MCP_PROTOCOL_NEGOTIATION=legacy` forces legacy). A server that answers `initialize` works with both client eras (dual-era rule: legacy client + dual/legacy server works).
- Minimal stdio flow to implement (newline-delimited JSON-RPC on stdin/stdout, logs only on stderr):
  1. client `{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"x","version":"1"}}}`; server replies `result.protocolVersion` (same version if supported), `capabilities:{"tools":{}}`, `serverInfo`.
  2. client notification `{"jsonrpc":"2.0","method":"notifications/initialized"}` (no response).
  3. `tools/list` -> `result.tools[]` with `name`, `description`, `inputSchema`.
  4. `tools/call` with `params:{name,arguments}` -> `result.content[{type:"text",text}]`, `isError`.
  Unknown method: JSON-RPC error -32601.

## ollama_models.json
`core/zavisha_core/data/ollama_models.json`: 10 entries, 3 GB to 40 GB (`name`, `min_memory_gb`, `family`, `note`). Sizes are estimates for Q4 quantisation, not measured. `scripts/sync_core.py::_is_payload` excludes only `__pycache__` and `.pyc`, so the JSON **is** vendored into `plugins/*/lib`.

## Pins
- SPECKIT_VERSION = v1.4.8 (published 2026-12-04)
- CC_REVIEW_SOURCE = https://github.com/rhuss/cc-review (v1.10.0, MIT; local-clone marketplace install `cc-review-plugin-development`); flags `--no-fix`, `--profile quick|thorough` (also `ci`), `--spec <path>`; output `review-findings.md` (Markdown); requires jq 1.6+, yq (mikefarah) 4.18+, bash, Python 3.9+, gh; Windows unsupported/undocumented, jq missing locally -> stage `skipped` with note
- GLINER2_VERSION = 2.2.0 (install `gliner2[local]`)
- GLINER2_MODEL_SIZE_MB = 1228 (decimal; 1171 MiB; repo total 1245 MB)
- MCP_PROTOCOL_VERSION = 2025-11-25 for the `initialize` handshake (latest spec revision 2026-07-28 is stateless; server should answer `initialize` and optionally `server/discover`)
- OLLAMA_ANTHROPIC_COMPAT = yes, from v0.14.0 (local 0.40.19; endpoint /v1/messages; base URL http://localhost:11434)
