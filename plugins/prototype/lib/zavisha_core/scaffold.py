"""Init scaffold: plan the files a project needs (pure), then apply them all-or-nothing."""
from __future__ import annotations

import copy
import json
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Callable, Literal

import yaml

from .config import ConfigError, validate_config
from .i18n import localize_template
from .profiles import DEFAULT_TIERS
from .results import CheckResult, CheckStatus

MD_BEGIN, MD_END = "<!-- zavisha:begin -->", "<!-- zavisha:end -->"
GI_BEGIN, GI_END = "# zavisha:begin", "# zavisha:end"
BOM = "\ufeff"

DENY_RULES = ["Read(raw/**)"]
# Older templates wrote these; a deny rule beats a hook's allow, so they would block the click-to-approve flow.
RETIRED_DENY_RULES = ["Bash(*approve.py*)", "PowerShell(*approve.py*)"]
ASK_RULES = ["Bash(git push*)", "PowerShell(git push*)"]

KNOWLEDGE_FILES = ("index", "log", "product", "domain", "architecture")

# agent template stem -> model tier key in models.tiers
AGENT_TIERS = {
    "zavisha-implementer": "build",
    "zavisha-task-reviewer": "review_task",
    "zavisha-final-reviewer": "review_final",
    "zavisha-source-analyst": "explore",
}

BRANCH_HINT = "git switch -c zavisha/init"
INIT_BRANCH = "zavisha/init"

# Team install: the project's .claude/settings.json names the marketplace and enables the plugins,
# so Claude Code offers them to everyone who opens the repository. Same shape as `--scope project`.
MARKETPLACE = "zavisha"
MARKETPLACE_SOURCE = {"source": "github", "repo": "arturfurmanczyk/zavisha"}
TEAM_PLUGINS = ("zavisha", "analyst", "architect", "publish", "privacy")


@dataclass
class Change:
    path: Path  # relative to the project root
    action: Literal["create", "update", "skip", "error"]
    reason: str
    content: str | None = None  # full new content for create/update


def _read(path: Path) -> str:
    # newline="" keeps CRLF/LF exactly as on disk, so untouched text stays byte-identical
    with open(path, encoding="utf-8", newline="") as fh:
        return fh.read()


def upsert_block(text: str, block: str, begin: str = MD_BEGIN, end: str = MD_END) -> str:
    """Insert the marked block at the end of text, or replace an existing one; the rest stays unchanged."""
    nl = "\r\n" if "\r\n" in text else "\n"
    body = nl.join(block.strip("\r\n").splitlines())
    wrapped = f"{begin}{nl}{body}{nl}{end}"
    start = text.find(begin)
    if start != -1:
        stop = text.find(end, start + len(begin))
        if stop == -1:
            raise ValueError(f"found '{begin}' without a matching '{end}'")
        return text[:start] + wrapped + text[stop + len(end):]
    if end in text:
        raise ValueError(f"found '{end}' without a matching '{begin}'")
    prefix = text
    if prefix:
        if not prefix.endswith("\n"):
            prefix += nl
        prefix += nl
    return prefix + wrapped + nl


def merge_settings(existing: dict, deny: list[str], ask: list[str], team_plugins: list[str] | None = None) -> dict:
    """Add missing deny/ask rules without duplicates and drop the retired deny rules (RETIRED_DENY_RULES);
    every other rule stays in its place. Returns a new dict.

    With team_plugins, also add the Zavisha marketplace and enable those plugins for the project;
    a plugin the user disabled (`false`) stays disabled.
    """
    merged = copy.deepcopy(existing)
    if team_plugins:
        markets = merged.setdefault("extraKnownMarketplaces", {})
        enabled = merged.setdefault("enabledPlugins", {})
        if not isinstance(markets, dict):
            raise ValueError("'extraKnownMarketplaces' is not an object")
        if not isinstance(enabled, dict):
            raise ValueError("'enabledPlugins' is not an object")
        markets.setdefault(MARKETPLACE, {"source": dict(MARKETPLACE_SOURCE)})
        for plugin in team_plugins:
            enabled.setdefault(f"{plugin}@{MARKETPLACE}", True)
    perms = merged.setdefault("permissions", {})
    if not isinstance(perms, dict):
        raise ValueError("'permissions' is not an object")
    for key, rules in (("deny", deny), ("ask", ask)):
        current = perms.setdefault(key, [])
        if not isinstance(current, list):
            raise ValueError(f"'permissions.{key}' is not a list")
        if key == "deny":
            current[:] = [r for r in current if r not in RETIRED_DENY_RULES]
        for rule in rules:
            if rule not in current:
                current.append(rule)
    return merged


def _split_frontmatter(text: str) -> tuple[str, str] | None:
    if not text.startswith("---"):
        return None
    stop = text.find("\n---", 3)
    if stop == -1:
        return None
    return text[: stop + 4], text[stop + 4:]


def render_agent(template: str, model: str) -> str:
    """Substitute {{model}} in the template's frontmatter only."""
    parts = _split_frontmatter(template)
    if parts is None:
        raise ValueError("agent template has no frontmatter")
    head, body = parts
    return head.replace("{{model}}", model) + body


def _is_managed(text: str) -> bool:
    parts = _split_frontmatter(text)
    if parts is None:
        return False
    try:
        meta = yaml.safe_load(parts[0][3:-4])
    except yaml.YAMLError:
        return False
    return isinstance(meta, dict) and meta.get("zavisha-managed") is True


def _locate(root: Path, rel: Path) -> tuple[Path, str | None]:
    """Where to write rel: itself, or the real file behind a link (file or directory) inside the project."""
    root_real = root.resolve()
    real = (root / rel).resolve()
    if real == root_real / rel:
        return rel, None
    try:
        return real.relative_to(root_real), None
    except ValueError:
        return rel, (f"'{rel.as_posix()}' is a link to '{real.as_posix()}' outside the project; "
                     "init does not write outside the project, update it by hand")


def _planned(root: Path, rel: str, build: Callable[[Path], Change]) -> Change:
    """Build a change for rel, following links to their real target inside the project."""
    asked = Path(rel)
    target, problem = _locate(root, asked)
    if problem:
        return Change(asked, "error", problem)
    change = build(target)
    if target != asked:
        change.reason += f" (via link '{asked.as_posix()}')"
    return change


def _new_or_skip(root: Path, rel: Path, content: str) -> Change:
    if (root / rel).exists():
        return Change(rel, "skip", "already exists; init never overwrites it")
    return Change(rel, "create", "new file", content)


def _upsert_change(root: Path, rel: Path, block: str, begin: str, end: str) -> Change:
    path = root / rel
    if not path.exists():
        return Change(rel, "create", "new file with the Zavisha block", upsert_block("", block, begin, end))
    try:
        old = _read(path)
        new = upsert_block(old, block, begin, end)
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        return Change(rel, "error", f"cannot update: {exc}")
    if new == old:
        return Change(rel, "skip", "Zavisha block is up to date")
    return Change(rel, "update", "add or refresh the Zavisha block; the rest is kept", new)


def _no_duplicate_keys(pairs: list[tuple[str, object]]) -> dict:
    """json object_pairs_hook: a repeated key would be merged silently by json.loads, so refuse it."""
    seen: dict = {}
    for key, value in pairs:
        if key in seen:
            raise ValueError(f"duplicate key '{key}'")
        seen[key] = value
    return seen


def _settings_change(root: Path, rel: Path, team_plugins: list[str] | None = None) -> Change:
    path = root / rel
    existing: dict = {}
    bom = ""
    if path.exists():
        try:
            text = _read(path)
            if text.startswith(BOM):  # common on Windows (Notepad, PowerShell 5); kept on write
                bom, text = BOM, text[len(BOM):]
            existing = json.loads(text, object_pairs_hook=_no_duplicate_keys)
        except (OSError, UnicodeDecodeError, ValueError) as exc:  # JSONDecodeError is a ValueError
            return Change(rel, "error", f"invalid JSON, fix it by hand first: {exc}")
        if not isinstance(existing, dict):
            return Change(rel, "error", "settings must be a JSON object; fix it by hand first")
    try:
        merged = merge_settings(existing, DENY_RULES, ASK_RULES, team_plugins)
    except ValueError as exc:
        return Change(rel, "error", f"cannot merge settings: {exc}")
    content = bom + json.dumps(merged, indent=2, ensure_ascii=False) + "\n"
    what = "permission rules" + (" and team plugins (" + ", ".join(team_plugins) + ")" if team_plugins else "")
    if not path.exists():
        return Change(rel, "create", f"{what} for Zavisha", content)
    if merged == existing:
        return Change(rel, "skip", f"{what} already present")
    return Change(rel, "update", f"add missing {what}; existing settings are kept", content)


def _agent_change(root: Path, rel: Path, content: str) -> Change:
    path = root / rel
    if not path.exists():
        return Change(rel, "create", "new Zavisha agent", content)
    try:
        old = _read(path)
    except (OSError, UnicodeDecodeError) as exc:
        return Change(rel, "error", f"cannot read: {exc}")
    if not _is_managed(old):
        return Change(rel, "skip", "user-owned agent (no 'zavisha-managed: true'); left untouched")
    if old == content:
        return Change(rel, "skip", "agent is up to date")
    if "\r\n" in old and "\n" not in old.replace("\r\n", ""):  # the file is CRLF throughout (git autocrlf)
        content = content.replace("\r\n", "\n").replace("\n", "\r\n")
        if old == content:
            return Change(rel, "skip", "agent is up to date (line endings differ only)")
    return Change(rel, "update", "refresh Zavisha-managed agent", content)


def _agent_content(template: Path, tiers: dict[str, str]) -> str:
    if template.stem not in AGENT_TIERS:
        raise ValueError(f"unknown agent template '{template.name}'")
    return render_agent(_read(template), tiers[AGENT_TIERS[template.stem]])


def _stamp_dates(text: str, today: date) -> str:
    """Set the first 'date:' and 'review_by:' frontmatter lines: today, and half a year later."""
    parts = _split_frontmatter(text)
    if parts is None:
        return text
    head, body = parts
    for key, value in (("date", today), ("review_by", today + timedelta(days=182))):
        head = re.sub(rf"(?m)^{key}: [^\r\n]*", f"{key}: {value.isoformat()}", head, count=1)
    return head + body


def plan_init(root: Path, config: dict, templates_dir: Path,
              team_plugins: list[str] | None = None, *, today: date | None = None) -> list[Change]:
    """Plan every file init needs. Pure: reads the project, writes nothing. Raises ConfigError.

    team_plugins: plugins to enable for everyone who opens the repository (see TEAM_PLUGINS).

    A planned path that is a link (or lies under a linked directory) is planned at its real
    target when that is inside the project, so the link survives; a target outside is an error.
    """
    validate_config(config)
    unknown = sorted(set(team_plugins or ()) - set(TEAM_PLUGINS))
    if unknown:
        raise ConfigError(f"unknown team plugin '{unknown[0]}': use {', '.join(TEAM_PLUGINS)}")
    root, templates_dir = Path(root), Path(templates_dir)
    project = templates_dir / "project"
    config_text = yaml.safe_dump(config, sort_keys=False, allow_unicode=True)
    md_block = _read(project / "claude-md-block.md")
    gi_block = _read(project / "gitignore-block.txt")
    changes = [_planned(root, ".zavisha/config.yml", lambda p: _new_or_skip(root, p, config_text))]
    lang = str(config.get("language") or "en")
    today = today or date.today()
    for name in KNOWLEDGE_FILES:
        text = _stamp_dates(localize_template(_read(templates_dir / "knowledge" / f"{name}.md"), lang), today)
        changes.append(_planned(root, f"knowledge/{name}.md", lambda p, t=text: _new_or_skip(root, p, t)))
    changes.append(_planned(root, "CLAUDE.md", lambda p: _upsert_change(root, p, md_block, MD_BEGIN, MD_END)))
    changes.append(_planned(root, ".claude/settings.json", lambda p: _settings_change(root, p, team_plugins)))
    changes.append(_planned(root, ".gitignore", lambda p: _upsert_change(root, p, gi_block, GI_BEGIN, GI_END)))
    tiers = {**DEFAULT_TIERS, **((config.get("models") or {}).get("tiers") or {})}
    for template in sorted((templates_dir / "agents").glob("*.md")):
        content = _agent_content(template, tiers)
        changes.append(_planned(root, f".claude/agents/{template.name}",
                                lambda p, c=content: _agent_change(root, p, c)))
    return changes


def _cleanup(temps: list[Path], made_dirs: list[Path]) -> None:
    for tmp in temps:
        try:
            tmp.unlink()
        except OSError:
            pass
    for d in reversed(made_dirs):
        try:
            d.rmdir()
        except OSError:
            pass


def apply_changes(root: Path, changes: list[Change]) -> list[CheckResult]:
    """Write every create/update or nothing at all.

    Any 'error' change aborts before touching the disk. Otherwise all contents go to temporary
    files next to their targets first, then each is moved into place with os.replace; a failure
    at any point removes temporaries and created directories and restores replaced files.
    """
    root = Path(root)
    errors = [c for c in changes if c.action == "error"]
    if errors:
        return [CheckResult("init.write", CheckStatus.ERROR, f"{c.reason}; nothing was written",
                            c.path.as_posix()) for c in errors]
    writes = [c for c in changes if c.action in ("create", "update")]
    temps: list[Path] = []
    made_dirs: list[Path] = []
    staged: list[tuple[Change, Path, Path]] = []
    current: Change | None = None
    try:
        for change in writes:
            current = change
            target = root / change.path
            missing, d = [], target.parent
            while not d.exists():
                missing.append(d)
                d = d.parent
            for d in reversed(missing):
                d.mkdir()
                made_dirs.append(d)
            if change.action == "create" and (target.exists() or target.is_symlink()):
                raise FileExistsError(f"{change.path.as_posix()} appeared after planning")
            fd, name = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".zavisha-tmp")
            tmp = Path(name)
            temps.append(tmp)
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
                fh.write(change.content or "")
            staged.append((change, tmp, target))
    except Exception as exc:  # noqa: BLE001 - any failure must leave the project untouched
        _cleanup(temps, made_dirs)
        where = current.path.as_posix() if current else None
        return [CheckResult("init.write", CheckStatus.ERROR, f"{exc}; nothing was written", where)]

    backups: dict[Path, bytes] = {}
    done: list[Path] = []
    try:
        for change, tmp, target in staged:
            current = change
            if target.exists():
                backups[target] = target.read_bytes()
            os.replace(tmp, target)
            done.append(target)
    except Exception as exc:  # noqa: BLE001
        stuck: list[Path] = []
        for target in reversed(done):
            try:
                if target in backups:
                    target.write_bytes(backups[target])
                else:
                    target.unlink()
            except OSError:
                stuck.append(target)
        _cleanup([t for _, t, _ in staged if t.exists()], made_dirs)
        where = current.path.as_posix() if current else None
        if not stuck:
            return [CheckResult("init.write", CheckStatus.ERROR, f"{exc}; all changes were rolled back", where)]
        return [CheckResult("init.write", CheckStatus.ERROR,
                            f"{exc}; rollback incomplete: {len(stuck)} file(s) could not be restored", where)] + [
            CheckResult("init.restore", CheckStatus.ERROR,
                        "could not be restored after the failed run; it holds the new content: check it by hand "
                        "(git diff / git status)", _rel_to(target, root)) for target in reversed(stuck)]

    results = []
    for c in changes:
        status = CheckStatus.SKIPPED if c.action == "skip" else CheckStatus.PASSED
        msg = {"create": "created", "update": "updated"}.get(c.action, f"skipped: {c.reason}")
        results.append(CheckResult(f"init.{c.action}", status, msg, c.path.as_posix()))
    return results


def _rel_to(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def create_branch(root: Path, name: str = INIT_BRANCH, run: Callable = subprocess.run) -> CheckResult:
    """Create and switch to `name` when on main/master or a detached HEAD; otherwise do nothing."""
    head = _git(root, run, "symbolic-ref", "--short", "HEAD")
    branch = head.stdout.strip() if head is not None and head.returncode == 0 else None
    if branch not in (None, "main", "master"):
        return CheckResult("init.branch", CheckStatus.PASSED, f"already on branch '{branch}'")
    made = _git(root, run, "switch", "-c", name)
    if made is None or made.returncode != 0:
        detail = (made.stderr.strip().splitlines() or [""])[-1] if made is not None else ""
        return CheckResult("init.branch", CheckStatus.FAILED,
                           f"cannot create branch '{name}' ({detail}); choose another name: `git switch -c <name>`")
    return CheckResult("init.branch", CheckStatus.PASSED, f"created branch '{name}'")


def _git(root: Path, run: Callable, *args: str):
    try:
        return run(
            ["git", "--no-optional-locks", "-C", str(root), *args],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
    except (OSError, ValueError):
        return None


def _dirty_paths(output: str) -> list[str]:
    """Paths from `git status --porcelain=v1 -z` (both sides of a rename or copy)."""
    paths: list[str] = []
    fields = output.split("\0")
    i = 0
    while i < len(fields):
        entry = fields[i]
        i += 1
        if len(entry) < 4:
            continue
        paths.append(entry[3:])
        if entry[0] in "RC" or entry[1] in "RC":
            if i < len(fields) and fields[i]:
                paths.append(fields[i])
            i += 1
    return paths


def _overlaps(dirty: str, planned: str) -> bool:
    dirty, planned = dirty.rstrip("/"), planned.rstrip("/")
    return dirty == planned or planned.startswith(dirty + "/") or dirty.startswith(planned + "/")


def preflight(root: Path, run: Callable = subprocess.run, *, command: str = "init",
              branch_hint: str = BRANCH_HINT, paths: list[str] | None = None,
              allow_branch: bool = False) -> list[CheckResult]:
    """Refuse to write outside git, on main/master, on a detached HEAD or with uncommitted changes.

    `command` and `branch_hint` only change the wording of the refusals (default: init).
    With `paths` (the files the command will write), only uncommitted changes in those paths block;
    any other change is listed and left alone. With `allow_branch`, being on main/master or a
    detached HEAD passes, because the caller creates the branch itself."""
    inside = _git(root, run, "rev-parse", "--is-inside-work-tree")
    if inside is None or inside.returncode != 0 or inside.stdout.strip() != "true":
        return [CheckResult("init.preflight.git", CheckStatus.FAILED,
                            f"not a git repository: run `git init`, commit your files, then `{branch_hint}`")]
    results = []
    head = _git(root, run, "symbolic-ref", "--short", "HEAD")
    branch = head.stdout.strip() if head is not None and head.returncode == 0 else None
    if branch in (None, "main", "master") and allow_branch:
        where = f"on '{branch}'" if branch else "on a detached HEAD"
        results.append(CheckResult("init.preflight.branch", CheckStatus.PASSED,
                                   f"{where}; the branch is created before writing"))
    elif branch in (None, "main", "master"):
        where = f"on '{branch}'" if branch else "on a detached HEAD"
        results.append(CheckResult("init.preflight.branch", CheckStatus.FAILED,
                                   f"{command} never writes {where}; create a branch first: `{branch_hint}`"))
    else:
        results.append(CheckResult("init.preflight.branch", CheckStatus.PASSED, f"branch '{branch}'"))
    status = _git(root, run, "status", "--porcelain=v1", "-z", "--untracked-files=all")
    if status is None or status.returncode != 0:
        results.append(CheckResult("init.preflight.clean", CheckStatus.FAILED,
                                   "cannot read `git status`; commit or stash your changes and retry"))
    elif paths is not None:
        dirty = _dirty_paths(status.stdout)
        conflicts = sorted({d for d in dirty if any(_overlaps(d, p) for p in paths)})
        others = sorted(set(dirty) - set(conflicts))
        if conflicts:
            results.append(CheckResult("init.preflight.clean", CheckStatus.FAILED,
                                       f"uncommitted changes in files {command} writes: {', '.join(conflicts)}; "
                                       "commit or stash them first"))
        else:
            shown = ", ".join(others[:5]) + (f" and {len(others) - 5} more" if len(others) > 5 else "")
            note = f"; left untouched: {shown}" if others else ""
            results.append(CheckResult("init.preflight.clean", CheckStatus.PASSED,
                                       f"no uncommitted changes in the files {command} writes{note}"))
    elif status.stdout.strip():
        results.append(CheckResult("init.preflight.clean", CheckStatus.FAILED,
                                   "uncommitted changes: commit or stash them first (`git commit`)"))
    else:
        results.append(CheckResult("init.preflight.clean", CheckStatus.PASSED, "working tree clean"))
    return results
