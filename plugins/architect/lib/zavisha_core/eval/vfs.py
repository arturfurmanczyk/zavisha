"""Read-only virtual workspace with emulated Read, Glob, Grep and Skill tools.

The batch executor runs a skill through the Messages API and answers the model's tool calls here
instead of in a real Claude Code session. The model sees two roots:

- ``C:/plugins/<plugin>/...``: the repo's plugin files, read only;
- ``C:/project``: the empty working directory.

Hidden (spec 8.4, maker kept apart from grader): ``plugins/*/evals/**`` (cards, cases, answer keys),
every path with a ``raw`` segment, ``..`` and everything outside the two roots. A hidden or missing
path gives the same error, ``not found or not allowed``, with no content.

The ``without`` arm is the control, so it also hides the whole plugin under test, ``plugins/<plugin>/**``
(post-pilot fix 1): its skills and the references, templates and scripts they rely on, like a plugin the
native runner did not load. In the pilot every without run found ``SKILL.md`` with Glob and Read and applied
it. Other plugins stay visible; until a case names the plugin under test, every plugin is hidden there.

Skill presentation follows docs/research/2026-12-plan06-eval.md, section 2 and the Pins list
(SKILL_LISTING_LINE, SKILL_TOOL_CALL, SKILL_CONTENT_MESSAGE, SLASH_COMMAND_BLOCK).
"""
from __future__ import annotations

import os
import re
import shlex
from dataclasses import dataclass
from pathlib import Path

import yaml

from .suite import Arm, SuiteCase

NOT_ALLOWED = "not found or not allowed"
DRIVE = "C:"
PLUGINS = "C:/plugins"
PROJECT = "C:/project"
SYSTEM_PROMPT_FILE = Path(__file__).resolve().parents[1] / "data" / "eval_system_prompt.md"
TOOL_ORDER = ("Read", "Glob", "Grep", "Skill")
READ_LIMIT = 2000
READ_LINE_CHARS = 2000
GLOB_LIMIT = 100
GREP_HEAD_LIMIT = 250
DESCRIPTION_CAP = 1536
SKILL_LISTING_HEADER = "The following skills are available for use with the Skill tool:"
_WILDCARD = re.compile(r"[*?\[{]")

TOOL_SCHEMAS: dict[str, dict] = {
    "Read": {
        "name": "Read",
        "description": (
            "Reads a file from the filesystem. file_path must be an absolute path. Reads up to 2000 lines "
            "from the start by default; offset (1-based line number) and limit read a part. Lines longer "
            "than 2000 characters are cut. Results use cat -n format, with line numbers starting at 1."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "file_path": {"type": "string", "description": "The absolute path to the file to read"},
                "offset": {"type": "integer", "description": "The line number to start reading from"},
                "limit": {"type": "integer", "description": "The number of lines to read"},
            },
            "required": ["file_path"],
        },
    },
    "Glob": {
        "name": "Glob",
        "description": (
            "Fast file pattern matching. Supports glob patterns like \"**/*.md\" or \"skills/**/SKILL.md\". "
            "Returns matching file paths, sorted."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "pattern": {"type": "string", "description": "The glob pattern to match files against"},
                "path": {"type": "string",
                         "description": "The directory to search in. Defaults to the working directory."},
            },
            "required": ["pattern"],
        },
    },
    "Grep": {
        "name": "Grep",
        "description": (
            "Searches file contents with a regular expression (Python re syntax). Filter files with glob. "
            "output_mode: files_with_matches (default, file paths), content (matching lines, supports "
            "-n and -C) or count (matches per file). head_limit limits the output to the first N lines or "
            "entries (default 250)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "pattern": {"type": "string", "description": "The regular expression to search for"},
                "path": {"type": "string",
                         "description": "File or directory to search in. Defaults to the working directory."},
                "glob": {"type": "string", "description": "Glob pattern to filter files (e.g. \"*.md\")"},
                "output_mode": {"type": "string", "enum": ["content", "files_with_matches", "count"]},
                "-i": {"type": "boolean", "description": "Case insensitive search"},
                "-n": {"type": "boolean", "description": "Show line numbers (content mode, default true)"},
                "-C": {"type": "integer", "description": "Lines of context before and after each match"},
                "head_limit": {"type": "integer", "description": "Limit output to the first N lines or entries"},
            },
            "required": ["pattern"],
        },
    },
    "Skill": {
        "name": "Skill",
        "description": (
            "Execute a skill within the main conversation. Use the exact name from the list of available "
            "skills (for example \"plugin:skill\"); args is optional free text for the skill."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "skill": {"type": "string", "description": "The skill name"},
                "args": {"type": "string", "description": "Optional arguments for the skill"},
            },
            "required": ["skill"],
        },
    },
}


class _ToolError(Exception):
    """A tool call that the model gets back as an error result."""


@dataclass(frozen=True)
class _Node:
    vpath: str
    real: Path | None  # None for the virtual empty C:/project
    is_dir: bool


@dataclass(frozen=True)
class _Skill:
    name: str  # "<plugin>:<skill>"
    plugin: str
    description: str
    invocable: bool
    vdir: str
    body: str
    arg_names: tuple[str, ...] = ()


def _norm(segment: str) -> str:
    # Windows ignores case and trailing dots or spaces in a name, so "Evals." opens "evals".
    return segment.lower().rstrip(". ")


def _hidden(parts: tuple[str, ...] | list[str]) -> bool:
    """parts are relative to the plugins root: (<plugin>, ...)."""
    if any(_norm(p) == "raw" for p in parts):
        return True
    return len(parts) >= 2 and _norm(parts[1]) == "evals"


def _glob_regex(pattern: str) -> re.Pattern[str]:
    out, i = [], 0
    while i < len(pattern):
        c = pattern[i]
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
            continue
        if pattern.startswith("**", i):
            out.append(".*")
            i += 2
            continue
        if c == "*":
            out.append("[^/]*")
        elif c == "?":
            out.append("[^/]")
        elif c == "{":
            end = pattern.find("}", i)
            if end == -1:
                out.append(re.escape(c))
            else:
                alts = pattern[i + 1:end].split(",")
                out.append("(?:" + "|".join(_glob_regex(a).pattern[:-2] for a in alts) + ")")
                i = end + 1
                continue
        elif c == "[":
            end = pattern.find("]", i + 1)
            if end == -1:
                out.append(re.escape(c))
            else:
                body = pattern[i + 1:end]
                if body.startswith("!"):
                    body = "^" + body[1:]
                out.append("[" + body.replace("\\", "\\\\") + "]")
                i = end + 1
                continue
        else:
            out.append(re.escape(c))
        i += 1
    return re.compile("".join(out) + r"\Z")


def _split_frontmatter(text: str) -> tuple[dict, str]:
    """Frontmatter counts only when the file's first line is ``---`` (SKILLSDOC)."""
    lines = text.split("\n")
    if lines and lines[0].rstrip("\r") == "---":
        for i in range(1, len(lines)):
            if lines[i].rstrip("\r") == "---":
                try:
                    data = yaml.safe_load("\n".join(lines[1:i]))
                except yaml.YAMLError:
                    data = None
                return (data if isinstance(data, dict) else {}), "\n".join(lines[i + 1:])
    return {}, text


class Workspace:
    def __init__(self, plugins_root: Path, arm: Arm, *, plugin: str | None = None):
        """plugin: the plugin under test. The native runner loads only that plugin, so the Skill tool
        and the slash expansion resolve only its skills. None means the plugin of the first case given
        to system_prompt or first_user_message; until one is given no skill resolves."""
        self.plugins_root = Path(plugins_root)
        self._root_real = self.plugins_root.resolve()
        self.arm = arm
        self.plugin = plugin
        self._pending: list[str] = []
        self._skills = self._load_skills()

    # ----- skills ---------------------------------------------------------------------------------

    def _load_skills(self) -> dict[str, _Skill]:
        skills: dict[str, _Skill] = {}
        for path in sorted(self.plugins_root.glob("*/skills/*/SKILL.md")):
            plugin, skill_dir = path.parents[2].name, path.parent.name
            fm, body = _split_frontmatter(path.read_text(encoding="utf-8").replace("\r\n", "\n"))
            name = f"{plugin}:{fm.get('name') or skill_dir}"
            arg_names = fm.get("arguments")
            arg_names = tuple(str(a) for a in arg_names) if isinstance(arg_names, list) else ()
            desc = " ".join(str(fm[k]) for k in ("description", "when_to_use") if fm.get(k))
            if not desc:
                desc = next((line.strip() for line in body.split("\n") if line.strip()), "")
            desc = " ".join(desc.split())[:DESCRIPTION_CAP]
            skills[name] = _Skill(name, plugin, desc, fm.get("disable-model-invocation") is not True,
                                  f"{PLUGINS}/{plugin}/skills/{skill_dir}", body, arg_names)
        return skills

    def _is_hidden(self, parts: tuple[str, ...] | list[str]) -> bool:
        """parts are relative to the plugins root. The without arm also hides the plugin under test (every
        plugin while none is bound), so the control cannot read the skill it is compared against."""
        if _hidden(parts):
            return True
        if self.arm != "without" or not parts:
            return False
        return self.plugin is None or _norm(parts[0]) == _norm(self.plugin)

    def _resolve_skill(self, name: str) -> _Skill | None:
        skill = self._skills.get(name)
        return skill if skill is not None and skill.plugin == self.plugin else None

    def _bind(self, case: SuiteCase) -> None:
        if self.plugin is None:
            self.plugin = case.plugin

    @staticmethod
    def _skill_content(skill: _Skill, args: str) -> str:
        """SKILL_CONTENT_MESSAGE: header, blank line, body without frontmatter, then the arguments."""
        body = skill.body.lstrip("\n").replace("${CLAUDE_SKILL_DIR}", skill.vdir)
        try:
            argv = shlex.split(args)
        except ValueError:
            argv = args.split()
        # SKILLSDOC: $ARGUMENTS is the full string as typed; $ARGUMENTS[N] and its shorthand $N are
        # 0-based ($0 is the first argument) with shell-style quoting; an indexed placeholder without
        # an argument stays unchanged; a named placeholder ("arguments" frontmatter list, by position)
        # without an argument becomes empty; a backslash before such a $ keeps it literal. All in one
        # pass, so argument text that looks like a placeholder is never substituted again.
        names = "|".join(re.escape(n) for n in sorted(skill.arg_names, key=len, reverse=True))
        target = r"ARGUMENTS|\d" + (rf"|(?:{names})(?!\w)" if names else "")
        rx = re.compile(rf"\\\$(?={target})|\$ARGUMENTS\[(\d+)\]|\$ARGUMENTS|\$(\d+)"
                        + (rf"|\$({names})(?!\w)" if names else ""))
        received = False

        def sub(m: re.Match[str]) -> str:
            nonlocal received
            text = m.group(0)
            if text.startswith("\\"):
                return "$"
            if text == "$ARGUMENTS":
                received = True
                return args
            index = m.group(1) or m.group(2)
            n = int(index) if index is not None else skill.arg_names.index(m.group(3))
            if n < len(argv):
                received = True
                return argv[n]
            return text if index is not None else ""

        body = rx.sub(sub, body)
        if args and not received:
            body = body.rstrip("\n") + "\n\nARGUMENTS: " + args
        return f"Base directory for this skill: {skill.vdir}\n\n{body}"

    def pending_context(self) -> list[str]:
        """Skill content texts produced by Skill calls since the last call; the executor appends them
        as text blocks after the tool_result blocks of the same user message (ruling R6)."""
        out, self._pending = self._pending, []
        return out

    # ----- prompts --------------------------------------------------------------------------------

    def system_prompt(self, case: SuiteCase) -> list[dict]:
        self._bind(case)
        blocks = [{"type": "text", "text": SYSTEM_PROMPT_FILE.read_text(encoding="utf-8").strip()}]
        if self.arm == "with":
            listed = sorted((s for s in self._skills.values() if s.plugin == self.plugin and s.invocable),
                            key=lambda s: s.name)
            if listed:
                lines = [f"- {s.name}: {s.description}" if s.description else f"- {s.name}" for s in listed]
                blocks.append({"type": "text", "text": SKILL_LISTING_HEADER + "\n\n" + "\n".join(lines)})
        blocks[-1]["cache_control"] = {"type": "ephemeral"}
        return blocks

    def first_user_message(self, case: SuiteCase) -> dict:
        self._bind(case)
        prompt = case.case.prompt
        texts = self._expand_slash(prompt) if self.arm == "with" else None
        return {"role": "user", "content": [{"type": "text", "text": t} for t in (texts or [prompt])]}

    def _expand_slash(self, prompt: str) -> list[str] | None:
        """``/<plugin>:<skill> args`` typed by the user, emulated as SLASH_COMMAND_BLOCK followed by the
        SKILL_CONTENT_MESSAGE. Format unverified: the research saw the <command-name> block only for the
        built-in /model, not for a plugin skill. Change it here only. A skill with
        disable-model-invocation is still expanded: the user, not the model, invoked it."""
        m = re.match(r"/([\w.-]+:[\w.-]+)(?:\s+(.*))?\Z", prompt.strip(), re.S)
        skill = self._resolve_skill(m.group(1)) if m else None
        if skill is None:
            return None
        args = (m.group(2) or "").strip()
        block = (f"<command-name>/{skill.name}</command-name>"
                 f"<command-message>{skill.name}</command-message>"
                 f"<command-args>{args}</command-args>")
        return [block, self._skill_content(skill, args)]

    # ----- tools ----------------------------------------------------------------------------------

    def tools(self, allowed: list[str]) -> list[dict]:
        return [TOOL_SCHEMAS[name] for name in TOOL_ORDER if name in allowed]

    def call(self, name: str, args: dict) -> tuple[str, bool]:
        handler = {"Read": self._read, "Glob": self._glob, "Grep": self._grep, "Skill": self._skill}.get(name)
        if handler is None:
            return f"Unknown tool: {name}", True
        try:
            return handler(args if isinstance(args, dict) else {}), False
        except _ToolError as exc:
            return str(exc), True
        except (KeyError, TypeError, ValueError) as exc:
            return f"Invalid input for {name}: {exc!r}", True

    # ----- paths ----------------------------------------------------------------------------------

    def _node(self, raw: str) -> _Node:
        """Map a virtual path to a node, or raise the one 'not found or not allowed' error."""
        p = str(raw).strip().replace("\\", "/")
        if re.match(r"[A-Za-z]:", p):
            if p[0].upper() != DRIVE[0] or not p[2:].startswith("/"):
                raise _ToolError(NOT_ALLOWED)
            p = p[2:]
        elif p.startswith("/"):
            raise _ToolError(NOT_ALLOWED)
        else:
            p = "/project/" + p  # relative to the working directory
        segs = [s for s in p.split("/") if s not in ("", ".")]
        if not segs or any(s == ".." or ":" in s for s in segs):
            raise _ToolError(NOT_ALLOWED)
        root, rest = segs[0].lower(), segs[1:]
        if root == "project":
            if rest:
                raise _ToolError(NOT_ALLOWED)
            return _Node(PROJECT, None, True)
        if root != "plugins" or self._is_hidden(rest):
            raise _ToolError(NOT_ALLOWED)
        try:
            real = self.plugins_root.joinpath(*rest)
            if not real.exists():
                raise _ToolError(NOT_ALLOWED)
            real = real.resolve()
            rel = real.relative_to(self._root_real).parts
        except (OSError, ValueError):
            raise _ToolError(NOT_ALLOWED) from None
        if self._is_hidden(rel):
            raise _ToolError(NOT_ALLOWED)
        return _Node("/".join((PLUGINS, *rel)), real, real.is_dir())

    def _files(self, node: _Node) -> list[tuple[str, Path]]:
        """Visible files under a node as (virtual path, real path), sorted by virtual path."""
        if node.real is None:
            return []
        if not node.is_dir:
            return [(node.vpath, node.real)]
        found = []
        for dirpath, dirnames, filenames in os.walk(node.real):
            base = Path(dirpath)
            rel_dir = base.relative_to(self._root_real).parts
            dirnames[:] = [d for d in dirnames if not self._is_hidden((*rel_dir, d))]
            for f in filenames:
                real = (base / f).resolve()
                try:
                    rel = real.relative_to(self._root_real).parts
                except ValueError:
                    continue
                if not self._is_hidden(rel) and real.is_file():
                    found.append(("/".join((PLUGINS, *rel_dir, f)), real))
        return sorted(found)

    @staticmethod
    def _text(real: Path) -> str:
        return real.read_bytes().decode("utf-8", errors="replace")

    # ----- Read -----------------------------------------------------------------------------------

    def _read(self, args: dict) -> str:
        node = self._node(args["file_path"])
        if node.is_dir:
            raise _ToolError(f"{node.vpath} is a directory, not a file. Use Glob to list its files.")
        offset = max(int(args.get("offset") or 1), 1)
        limit = max(int(args.get("limit") or READ_LIMIT), 1)
        lines = self._text(node.real).splitlines()
        if not lines:
            return "<system-reminder>Warning: the file exists but the contents are empty.</system-reminder>"
        if offset > len(lines):
            raise _ToolError(f"File is shorter than the provided offset ({offset}). "
                             f"The file has {len(lines)} lines.")
        chunk = lines[offset - 1:offset - 1 + limit]
        return "\n".join(f"{n:>6}\t{line[:READ_LINE_CHARS]}" for n, line in enumerate(chunk, start=offset))

    # ----- Glob -----------------------------------------------------------------------------------

    def _glob(self, args: dict) -> str:
        pattern = str(args["pattern"]).replace("\\", "/")
        base_arg = args.get("path") or PROJECT
        if re.match(r"[A-Za-z]:|/", pattern):
            segs = pattern.split("/")
            i = next((k for k, s in enumerate(segs) if _WILDCARD.search(s)), len(segs) - 1)
            base_arg, pattern = "/".join(segs[:i]) or "/", "/".join(segs[i:])
        node = self._node(base_arg)
        if not node.is_dir:
            raise _ToolError(f"{node.vpath} is not a directory")
        rx = _glob_regex(pattern)
        prefix = node.vpath + "/"
        hits = [v for v, _ in self._files(node) if rx.match(v[len(prefix):])]
        if not hits:
            return "No files found"
        out = "\n".join(hits[:GLOB_LIMIT])
        if len(hits) > GLOB_LIMIT:
            out += "\n(Results are truncated. Consider using a more specific path or pattern.)"
        return out

    # ----- Grep -----------------------------------------------------------------------------------

    def _grep(self, args: dict) -> str:
        try:
            rx = re.compile(str(args["pattern"]), re.IGNORECASE if args.get("-i") else 0)
        except re.error as exc:
            raise _ToolError(f"Invalid regex pattern: {exc}") from None
        node = self._node(args.get("path") or PROJECT)
        mode = args.get("output_mode") or "files_with_matches"
        if mode not in ("files_with_matches", "content", "count"):
            raise _ToolError(f"Invalid output_mode: {mode}")
        numbers = args.get("-n", True) is not False
        context = max(int(args.get("-C") or 0), 0)
        head = args.get("head_limit")
        head = GREP_HEAD_LIMIT if head is None else int(head)
        file_rx = _glob_regex(str(args["glob"]).replace("\\", "/")) if args.get("glob") else None
        prefix = node.vpath + "/"

        out: list[str] = []
        for vpath, real in self._files(node):
            if file_rx is not None:
                target = vpath.rsplit("/", 1)[-1] if "/" not in str(args["glob"]) else vpath[len(prefix):]
                if not file_rx.match(target):
                    continue
            text = self._text(real)
            if "\x00" in text:
                continue
            lines = text.splitlines()
            hits = [i for i, line in enumerate(lines) if rx.search(line)]
            if not hits:
                continue
            if mode == "files_with_matches":
                out.append(vpath)
            elif mode == "count":
                out.append(f"{vpath}:{len(hits)}")
            else:
                hit_set = set(hits)
                shown = sorted({j for i in hits for j in range(max(i - context, 0),
                                                              min(i + context + 1, len(lines)))})
                prev = None
                for j in shown:
                    if context and prev is not None and j != prev + 1:
                        out.append("--")
                    sep = ":" if j in hit_set else "-"
                    num = f"{j + 1}{sep}" if numbers else ""
                    out.append(f"{vpath}{sep}{num}{lines[j]}")
                    prev = j
        if head > 0:
            out = out[:head]
        if not out:
            return "No files found" if mode == "files_with_matches" else "No matches found"
        if mode == "files_with_matches":
            return f"Found {len(out)} files\n" + "\n".join(out)
        return "\n".join(out)

    # ----- Skill ----------------------------------------------------------------------------------

    def _skill(self, args: dict) -> str:
        name = str(args["skill"]).strip().lstrip("/")
        skill = self._resolve_skill(name) if self.arm == "with" else None
        if skill is None:
            raise _ToolError(f"Unknown skill: {name}")
        if not skill.invocable:
            raise _ToolError(f"Skill {name} cannot be used with the Skill tool: "
                             "it has disable-model-invocation set")
        self._pending.append(self._skill_content(skill, str(args.get("args") or "")))
        return f"Launching skill: {name}"
