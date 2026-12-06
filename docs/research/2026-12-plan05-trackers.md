# Plan 05 tracker MCP research (read-only)

Read on 2026-12-06. Nothing was installed, no account was created, and no tracker tool or API was called (ruling R4: no ClickUp tool call, no read of any owner task). Each fact names its source. "Unconfirmed" means the fact was not verified; the fallback says what the code does instead.

## ClickUp (claude.ai connector)
Source for this whole section: the connector's own tool schemas as shown to the controller (not called here). Argument names are exact.
- `clickup_create_task`: `name`, `list_id` (both required); optional `markdown_description`, `custom_fields` `[{id, value: string}]`, `tags`, `status`, `priority`, `assignees`, `parent`.
- `clickup_update_task`: `task_id` (required); optional `name`, `markdown_description`, `custom_fields` `[{id, value}]`. An empty value clears the field.
- `clickup_get_task`: `task_id`; `include: ["custom_fields", "description"]`. Custom fields come back as `{id, name, type, value}`. Without `description` in `include`, the description summary truncates at 10k characters. Always pass both includes.
- `clickup_filter_tasks`: `list_ids`, `custom_fields` `[{field_id, operator, value}]`. On text fields `==` is exact match. Paginated: `has_more`, `next_page`; the code must follow pages until `has_more` is false.
- `clickup_get_custom_fields`: `list_id`; returns field ids, types and options.
- **Hazard:** an unrecognized `field_id` silently drops ALL custom-field filters and returns unfiltered results. An identity search must first check the id with `clickup_get_custom_fields`, and must re-verify each returned task's field value client-side (never trust a non-empty result as a match).
- Description format on read (Markdown or plain text): **not checked** (no owner task read, per R4). Fallback: normalization handles both (strip Markdown markers and collapse whitespace before comparing hashes; compare normalized text only).
- Write side, public API: `markdown_content` is used instead of `description` when both are sent (https://developer.clickup.com/reference/createtask.md); the connector exposes this as `markdown_description`.
- Tool naming in Claude Code, see the Claude Code section below. In this desktop session ClickUp tools appear as `mcp__<uuid>__clickup_create_task`. Conclusion: match tools by suffix (`__clickup_create_task`), never by a fixed server segment.

## Atlassian (Rovo MCP server)
- Endpoint: https://mcp.atlassian.com/v2/mcp; tools require MCP v2; flat paginated tool list at `https://mcp.atlassian.com/v2/mcp?tools=all` (https://support.atlassian.com/atlassian-rovo-mcp-server/docs/getting-started-with-the-atlassian-remote-mcp-server/). By default the server advertises a few primary tools and the rest are found via `discover`/`execute` (https://developer.atlassian.com/cloud/rovo-mcp/).
- Tool names (https://support.atlassian.com/atlassian-rovo-mcp-server/docs/supported-tools/): `getAccessibleAtlassianResources` (lists sites with `cloudId`; the page calls it the required first call, every tool needs `cloudId`), `createJiraIssue`, `editJiraIssue`, `getJiraIssue`, `searchJiraIssuesUsingJql`; also `getJiraIssueTypeMetaWithFields`, `listJiraProjects`, `listJiraProjectIssueTypesMetadata`, `transitionJiraIssue`, `addOrEditJiraIssueComment`, `lookupJiraAccountId`, `getContentFormatGuide` (via `executeRead`). Delete tools are disabled by default (admin enables); Zavisha never needs them.
- Argument schemas: Atlassian's own pages list names only, not arguments. The arguments below come from a third-party mirror (https://docs.composio.dev/toolkits/atlassian_mcp.md, partial read) and are **unconfirmed against Atlassian**; the code must read the live tool schema in the session when possible.
  - `createJiraIssue`: required `cloudId`, `projectKey`, `issueType`, `summary`; optional `description`, `contentFormat` (`markdown` or `html`; default markdown), `assignee`, `priority`, `labels`, `parent`, `assignToSprint`, `additional_fields` (object keyed by field name or `customfield_*` id).
  - `editJiraIssue`: `cloudId`, `issueIdOrKey`; `fields` and/or `additional_fields` (keyed by name or `customfield_*`; explicit `null` clears); `contentFormat` for description and environment (default markdown).
  - `getJiraIssue`: required `cloudId`, `issueIdOrKey`; optional `fields` (array of custom field ids), `fieldsByKeys`, `view` (`compact`|`evidence`|`full`), `expand`, `responseContentFormat` (`markdown`|`html`, default markdown).
  - `searchJiraIssuesUsingJql`: parameters `jql`, `fields`, `maxResults`, `nextPageToken`, `cloudId`, `responseContentFormat` named in the mirror; types and required flags **unconfirmed**. Fallback: pass `cloudId` and `jql`, ask for the custom field in `fields`, follow `nextPageToken` until absent.
- Description format: Markdown by default, HTML optional via `contentFormat`; the mirror lists no ADF value. A developer-community report says the description write path accepts only Markdown and drops ADF media nodes on edit (https://community.developer.atlassian.com/t/rovo-mcp-server-no-attachment-upload-tool-and-description-drops-adf-media-nodes-on-edit/101278). Plan: send Markdown, never ADF. Reading with `responseContentFormat: markdown` returns Markdown, so normalization compares Markdown-stripped text; unconfirmed round-trip fidelity (tables, links), so compare normalized text, never raw.
- Custom field on create: via `additional_fields` keyed by `customfield_<id>` (mirror, unconfirmed). Field ids come from `getJiraIssueTypeMetaWithFields`.
- JQL on a custom text field: standard Jira behavior (not verified in fetched docs, unconfirmed) is that single-line text custom fields support `~` (contains) and not `=`. Fallback for identity search: `cf[<id>] ~ "\"<token>\""` with a unique token, then verify exact equality of the returned field value client-side; if the field is not searchable, fall back to a `labels` entry holding the id token (`labels = "zv-<id>"` supports `=`).
- `cloudId`: call `getAccessibleAtlassianResources` once per run; if exactly one site, use it, otherwise stop and ask the user. The mirror says `cloudId` also accepts the site URL (unconfirmed).
- Known failure mode: `createJiraIssue` can return HTTP 200 with an error body (https://community.atlassian.com/forums/Rovo-questions/using-tool-createJiraIssue-and-receiving-status-200-with-error/qaa-p/3238867). Treat a result without an issue `key` as failure.
- Scopes needed: `read:jira:agent-interface`, `write:jira:agent-interface`, `search:jira:agent-interface` (https://forum.cursor.com/t/atlassian-mcp-createjiraissue-fails-missing-agent-interface-scopes-edit-read-work/172874; an org admin may need to enable Jira Search).

## Claude Code: tool names, permissions, hooks
Sources: https://code.claude.com/docs/en/mcp, /permissions, /hooks (read 2026-12-06).
- Naming: MCP tools are `mcp__<server>__<tool>`. Tools of connectors Claude Code fetches itself appear as `mcp__claude_ai_<server>__<tool>` (permissions page). Characters outside `A-Z a-z 0-9 _ -` in a server name become `_`. Plugin servers: `mcp__plugin_<plugin>_<server>__<tool>`. The desktop session here shows `mcp__<uuid>__<tool>`, so no fixed prefix can be assumed. Rule: match by suffix `__clickup_create_task` etc.
- Permission rules: `mcp__<server>__*` or `mcp__<server>__<tool>`. Allow-rule globs only after a literal `mcp__<server>__` prefix with a glob-free server segment; `mcp__*` as an allow rule is skipped and approves nothing. Deny and ask rules accept `mcp__*` across all servers. Conclusion: a permission rule cannot allow a tool across differing server names; the user must list each server prefix (or approve once at prompt). Rules with parentheses on `mcp__` are skipped.
- Hook matcher (PreToolUse): matcher filters on `tool_name`. Only letters, digits, `_`, `-`, space, `,`, `|` means exact string(s); any other character makes it an unanchored JavaScript regex. `mcp__memory` alone matches nothing (needs `.*`). So a matcher covering all server names is `mcp__.*__(clickup|createJira|editJira)` style regex, e.g. `mcp__.*(clickup_create_task|clickup_update_task|createJiraIssue|editJiraIssue)`. The hook script must also re-check `tool_name` itself with an anchored suffix test.
- Hook stdin JSON (PreToolUse): `session_id`, `transcript_path`, `cwd`, `permission_mode`, `hook_event_name`, `tool_name`, `tool_input`, `tool_use_id`.
- Hook result: exit 2 blocks and stderr goes to Claude; exit 0 with `hookSpecificOutput: {hookEventName: "PreToolUse", permissionDecision: "allow|deny|ask|defer", permissionDecisionReason}` is a decision; exit 0 with no output is no decision. Other exit codes are non-blocking errors; a timed-out hook does not block unless `onFailure: "block"`. Zavisha guard hooks therefore must exit 2 (or print deny) explicitly and set `onFailure: "block"` where the guard is a safety control.

## Limits
- Jira summary: 255 characters (consistent across community sources and Jira feature requests, e.g. https://jira.atlassian.com/browse/JIRAALIGN-4466; Atlassian docs do not state it, so treat as strongly likely). Jira description: 32,767 characters (community answers; JRACLOUD-63007 cites `jira.text.field.character.limit` default 32767; Atlassian's own article says "~32000"). Markdown is converted to ADF server-side, so use a safety margin.
- ClickUp name and description: **unconfirmed**. The create-task reference and help center state no maximum (https://developer.clickup.com/reference/createtask.md). The connector's read summary truncates at 10k characters unless `description` is included (see above), which is a read behavior, not a write limit. Fallback: cap the description at 50,000 characters (own conservative choice), name at 255, and on over-limit publish a truncated description with a visible "truncated, full text in repository" line.

## Pins
- CLICKUP_TOOLS = clickup_create_task, clickup_update_task, clickup_get_task, clickup_filter_tasks, clickup_get_custom_fields (match by suffix after `__`)
- CLICKUP_GET_TASK_INCLUDE = ["custom_fields", "description"]
- CLICKUP_FILTER_OPERATOR = "==" on text custom fields; verify `field_id` first (unknown id silently drops filters); follow `has_more`/`next_page`; re-verify values client-side
- CLICKUP_DESCRIPTION_FORMAT_ON_READ = unconfirmed (not checked); normalize both Markdown and plain text
- CLICKUP_MAX_DESCRIPTION = 50000 (unconfirmed, fallback; no documented limit); CLICKUP_MAX_NAME = 255 (unconfirmed, fallback)
- ATLASSIAN_TOOLS = getAccessibleAtlassianResources, createJiraIssue, editJiraIssue, getJiraIssue, searchJiraIssuesUsingJql, getJiraIssueTypeMetaWithFields (match by suffix; argument names partly unconfirmed, prefer the live schema)
- JIRA_DESCRIPTION_FORMAT = markdown (`contentFormat: "markdown"`, default); never ADF
- JIRA_CUSTOM_FIELD_ON_CREATE = `additional_fields: {"customfield_<id>": value}` (unconfirmed)
- JIRA_IDENTITY_JQL = `cf[<id>] ~ "\"<token>\""` plus client-side exact check; fallback `labels = "zv-<token>"`
- JIRA_CLOUD_ID = from getAccessibleAtlassianResources; one site auto, several -> ask
- JIRA_MAX_SUMMARY = 255
- JIRA_MAX_DESCRIPTION = 32767 (use 30000 as the working cap)
- CLAUDE_CODE_MCP_NAMING = `mcp__<server>__<tool>`; claude.ai connectors `mcp__claude_ai_<server>__<tool>`; desktop `mcp__<uuid>__<tool>`; match by suffix
- HOOK_MATCHER = unanchored JS regex when it contains non-word characters, e.g. `mcp__.*(clickup_create_task|clickup_update_task|createJiraIssue|editJiraIssue)`; permission allow rules cannot wildcard the server segment
- HOOK_INPUT_FIELDS = session_id, transcript_path, cwd, permission_mode, hook_event_name, tool_name, tool_input, tool_use_id; block with exit 2
