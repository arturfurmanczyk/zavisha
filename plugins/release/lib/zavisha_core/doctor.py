"""Health check of a project's Zavisha setup (read-only).

`run_doctor` returns one `CheckResult` per check and never raises: an exception inside a check becomes an
`error` row for that check and the others still run. Every external effect goes through the injected
`which` / `run` / `ollama` / `hw`. Nothing is installed, pulled, downloaded, deleted or written: a missing
piece is a `failed` row that carries the command for the human, printed and never run. The NER worker is
only probed offline (never `allow_download`).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Callable

import yaml

from .adapters import openspec as _openspec
from .adapters import speckit as _speckit
from .code_review import INSTALL_HINTS as _CR_HINTS
from .code_review import check_prerequisites, plugin_installed, plugin_listing
from .config import ConfigError, WorkshopConfig, load_config
from .diagram_pictures import find_renderer, pictures_check
from .hardware import Hardware, detect_hardware, recommend_model
from .judge import unavailable_reason
from .media import whisper_engine_status
from .ner import NerUnavailable, SubprocessNer
from .ollama import OllamaClient, OllamaError, is_unencrypted_remote, parse_local_model
from .prototype import find_browsers
from .publish_config import SETUP_COMMAND as _PUBLISH_SETUP
from .publish_config import destination as _publish_destination
from .publish_ledger import load_ledger as _load_ledger
from .results import CheckResult, CheckStatus
from .spec_engine import run_bounded
from .upgrade import actionable, plan_upgrade

TOOLS = ("git", "uv", "node", "npx", "claude", "codex", "gh", "jq", "specify", "openspec", "cc-review", "ollama")
CODEX_LOGIN_TIMEOUT_S = 15
ENGINE_TIMEOUT_S = 30
GUARD_PYTHON_TIMEOUT_S = 10
WINDOWS_STORE_ALIAS_EXIT = 9009
GUARD_PYTHON_FIX = ("install Python 3 (https://www.python.org/downloads/) with `python` on PATH, then check that "
                    "`python -c \"import sys\"` runs in a new terminal")
GUARD_PYTHON_ALIAS_FIX = ("install Python 3 (https://www.python.org/downloads/) and turn off the python App "
                          "Execution Alias (Settings > Apps > Advanced app settings > App execution aliases)")
NER_PROBE_TEXT = "Anna Kowalska works for Acme Ltd in Warsaw."
CATALOG = Path(__file__).with_name("data") / "ollama_models.json"
_VERSION_RE = re.compile(r"\d+\.\d+\.\d+")
_SPECKIT_LINE_RE = re.compile(r"\b(specify|cli)\b", re.IGNORECASE)
_OPENSPEC_LINE_RE = re.compile(r"\bopenspec\b", re.IGNORECASE)

SPECKIT_INSTALL = (f"uv tool install {_speckit.PACKAGE} --from "
                   f"git+https://github.com/github/spec-kit.git@{_speckit.PINNED_VERSION}")
OPENSPEC_INSTALL = f"npm install -g {_openspec.PACKAGE}@{_openspec.PINNED_VERSION}"
INSTALL_HINTS = {
    "git": "install Git (https://git-scm.com/downloads)",
    "uv": "install uv (https://docs.astral.sh/uv/getting-started/installation/)",
    "node": "install Node.js LTS (https://nodejs.org/)",
    "npx": "install Node.js LTS (https://nodejs.org/), it ships npx",
    "claude": _CR_HINTS["claude"],
    "gh": _CR_HINTS["gh"],
    "jq": _CR_HINTS["jq"],
    "specify": SPECKIT_INSTALL,
    "openspec": OPENSPEC_INSTALL,
    "codex": "install Codex CLI (npm i -g @openai/codex), then `codex login`",
    "ollama": "install Ollama (https://ollama.com/download), then `ollama serve`",
}


def _r(check_id: str, status: CheckStatus, message: str, location: str | None = None) -> CheckResult:
    return CheckResult(check_id, status, message, location)


class _Context:
    """Inputs of one doctor run plus values several checks share (computed at most once)."""

    def __init__(self, root: Path, which: Callable, run: Callable, ollama: OllamaClient | None,
                 hw: Hardware | None, templates_dir: Path | None = None) -> None:
        self.root, self.which, self.run, self._ollama, self._hw = root, which, run, ollama, hw
        self.templates_dir = templates_dir if templates_dir is not None else _templates_dir()
        self.cfg: WorkshopConfig | None = None
        self._cc: CheckResult | str | None = None
        self._plugins: CheckResult | str | None = None
        self._probe: tuple[str, list[dict]] | OllamaError | None = None

    def client(self) -> OllamaClient:
        if self._ollama is None:
            self._ollama = OllamaClient(self.cfg.ollama_host if self.cfg else WorkshopConfig().ollama_host)
        return self._ollama

    def cc_review(self) -> CheckResult | str:
        if self._cc is None:
            self._cc = check_prerequisites(self.root, which=self.which, run=self.run, listing=self.plugins)
        return self._cc

    def plugins(self) -> CheckResult | str:
        """`claude plugin list` output (asked once, shared by the plugin checks), or why it is unknown."""
        if self._plugins is None:
            exe = self.which("claude")
            self._plugins = (plugin_listing(self.root, exe, self.run) if exe else
                             _r("doctor.plugins", CheckStatus.UNVERIFIED, "claude not found; cannot list plugins"))
        return self._plugins

    def probe(self) -> tuple[str, list[dict]] | OllamaError:
        """(version, pulled models) of the Ollama server, or the OllamaError; asked once."""
        if self._probe is None:
            try:
                client = self.client()
                self._probe = (client.version(), client.models())
            except OllamaError as exc:
                self._probe = exc
        return self._probe

    def hardware(self) -> Hardware:
        return self._hw if self._hw is not None else detect_hardware(self.run)


def _templates_dir() -> Path | None:
    """The zavisha plugin templates: next to the vendored lib/ (plugin) or in plugins/zavisha (repo checkout)."""
    here = Path(__file__).resolve()
    for candidate in (here.parents[2] / "templates", here.parents[2] / "plugins" / "zavisha" / "templates"):
        if (candidate / "project").is_dir():
            return candidate
    return None


# --- checks ---------------------------------------------------------------------------------------

def check_config(ctx: _Context) -> list[CheckResult]:
    path = ctx.root / ".zavisha" / "config.yml"
    try:
        ctx.cfg = load_config(ctx.root)
    except ConfigError as exc:
        return [_r("doctor.config", CheckStatus.ERROR, str(exc), path.as_posix())]
    if not path.is_file():
        return [_r("doctor.config", CheckStatus.SKIPPED,
                   "no .zavisha/config.yml, defaults apply; run /zavisha:init to create it")]
    return [_r("doctor.config", CheckStatus.PASSED, "configuration is valid", path.as_posix())]


def _required_tools(cfg: WorkshopConfig | None) -> set[str]:
    required = {"git", "uv"}
    if cfg is not None:
        required.add("npx" if cfg.spec_engine == "openspec" else "specify")
        if cfg.judge == "codex":
            required.add("codex")
    return required


def _check_one_tool(ctx: _Context, name: str, required: set[str]) -> CheckResult:
    check_id = f"doctor.tool.{name}"
    if name == "cc-review":
        found = ctx.cc_review()
        if isinstance(found, str):
            return _r(check_id, CheckStatus.PASSED, "cc-review plugin is available")
        # Presence only; the prerequisites detail (and the install command) is shown once, in doctor.code-review.
        return _r(check_id, found.status, "cc-review is not usable here; see doctor.code-review for what is missing")
    path = ctx.which(name)
    if path:
        return _r(check_id, CheckStatus.PASSED, f"found at {path}")
    if name in required:
        return _r(check_id, CheckStatus.FAILED, f"{name} is required but not found; run: {INSTALL_HINTS[name]}")
    return _r(check_id, CheckStatus.SKIPPED, f"{name} not found (optional); to install: {INSTALL_HINTS[name]}")


def check_tools(ctx: _Context) -> list[CheckResult]:
    required = _required_tools(ctx.cfg)
    out: list[CheckResult] = []
    for name in TOOLS:
        try:
            out.append(_check_one_tool(ctx, name, required))
        except Exception as exc:  # noqa: BLE001 - one broken tool check must not hide the others
            out.append(_r(f"doctor.tool.{name}", CheckStatus.ERROR, f"the check crashed: {type(exc).__name__}: {exc}"))
    return out


def _engine_version(engine: str, text: str):
    """The engine's own version: a line naming the engine or the CLI first, else the first x.y.z."""
    named = _SPECKIT_LINE_RE if engine == "speckit" else _OPENSPEC_LINE_RE
    for line in text.splitlines():
        if named.search(line) and (m := _VERSION_RE.search(line)):
            return m
    return _VERSION_RE.search(text)


def check_engine_version(ctx: _Context) -> list[CheckResult]:
    check_id = "doctor.engine.version"
    if ctx.cfg is None:
        return [_r(check_id, CheckStatus.SKIPPED, "configuration is invalid; the engine is unknown")]
    if ctx.cfg.spec_engine == "speckit":
        exe, args, pinned, fix = ctx.which("specify"), ["version"], _speckit.PINNED_VERSION, SPECKIT_INSTALL
    else:
        exe, args, pinned, fix = ctx.which("openspec"), ["--version"], _openspec.PINNED_VERSION, OPENSPEC_INSTALL
    engine = ctx.cfg.spec_engine
    if not exe:
        note = " (npx runs the pinned version on demand)" if engine == "openspec" else ""
        return [_r(check_id, CheckStatus.SKIPPED, f"{engine} is not on PATH, version not checked{note}")]
    env = {**os.environ, "OPENSPEC_TELEMETRY": "0", "DO_NOT_TRACK": "1", "NO_COLOR": "1"}
    try:
        proc = ctx.run([exe, *args], cwd=ctx.root, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=ENGINE_TIMEOUT_S, env=env)
    except subprocess.TimeoutExpired:
        return [_r(check_id, CheckStatus.UNVERIFIED, f"`{engine} {args[0]}` timed out after {ENGINE_TIMEOUT_S} s")]
    except OSError as exc:
        return [_r(check_id, CheckStatus.UNVERIFIED, f"could not run `{engine} {args[0]}`: {exc}")]
    if proc.returncode != 0:
        return [_r(check_id, CheckStatus.UNVERIFIED, f"`{engine} {args[0]}` exited with code {proc.returncode}")]
    match = _engine_version(engine, (proc.stdout or "") + "\n" + (proc.stderr or ""))
    if not match:
        return [_r(check_id, CheckStatus.UNVERIFIED, f"cannot read a version from the output of `{engine} {args[0]}`")]
    if match.group(0) != pinned.lstrip("v"):
        return [_r(check_id, CheckStatus.FAILED,
                   f"{engine} is {match.group(0)} but this workshop is pinned to {pinned.lstrip('v')}; run: {fix}")]
    return [_r(check_id, CheckStatus.PASSED, f"{engine} {match.group(0)} matches the pinned version")]


def engine_conflict(root: Path, cfg: WorkshopConfig | None) -> str | None:
    """The `doctor.engine.conflict` message when the engine directories contradict each other or the
    configured engine, else None. Shared with `change.py engine-check` (the start skill's guard)."""
    root = Path(root)
    dirs = {"openspec": root / _openspec.ROOT_DIR, "speckit": root / _speckit.ROOT_DIR}
    paths = " and ".join(p.as_posix() for p in dirs.values())
    advice = "keep one engine and remove the other yourself (doctor deletes nothing)"
    if all(p.is_dir() for p in dirs.values()):
        return f"OpenSpec and Spec Kit must never share one repo, but both exist: {paths}; {advice}"
    if cfg is not None:
        for engine, other in (("speckit", "openspec"), ("openspec", "speckit")):
            if cfg.spec_engine == engine and dirs[other].is_dir():
                return (f"spec_engine is {engine} (expects {dirs[engine].as_posix()}) but the other engine's "
                        f"directory exists: {paths}; change spec_engine or {advice}")
    return None


def check_engine_conflict(ctx: _Context) -> list[CheckResult]:
    check_id = "doctor.engine.conflict"
    message = engine_conflict(ctx.root, ctx.cfg)
    if message:
        paths = " and ".join(p.as_posix() for p in (ctx.root / _openspec.ROOT_DIR, ctx.root / _speckit.ROOT_DIR))
        return [_r(check_id, CheckStatus.ERROR, message, paths)]
    return [_r(check_id, CheckStatus.PASSED, "no spec engine directory conflicts with the configuration")]


def _ollama_needed(cfg: WorkshopConfig) -> bool:
    return cfg.judge == "ollama" or cfg.sensitive_tasks == "local" or bool(cfg.models_local)


def _remote_http(cfg: WorkshopConfig) -> bool:
    return is_unencrypted_remote(cfg.ollama_host)


def _codex_login_mode(text: str) -> str:
    """The login mode named by `codex login status` and nothing else (no account, e-mail or key text)."""
    lowered = text.lower()
    if "chatgpt" in lowered:
        return "ChatGPT"
    if "api key" in lowered:
        return "API key"
    return "logged in"


def _check_codex_judge(ctx: _Context) -> CheckResult:
    """CLI present and signed in. Never sends a prompt (no `codex exec`) and installs nothing."""
    check_id = "doctor.judge"
    exe = ctx.which("codex")
    if not exe:
        return _r(check_id, CheckStatus.FAILED, f"judge 'codex' needs the Codex CLI; run: {INSTALL_HINTS['codex']}")
    try:
        proc = ctx.run([exe, "login", "status"], cwd=ctx.root, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=CODEX_LOGIN_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        return _r(check_id, CheckStatus.UNVERIFIED,
                  f"`codex login status` timed out after {CODEX_LOGIN_TIMEOUT_S} s; login not verified")
    except OSError as exc:
        return _r(check_id, CheckStatus.UNVERIFIED, f"could not run `codex login status`: {exc}")
    if proc.returncode != 0:
        return _r(check_id, CheckStatus.FAILED, "judge 'codex' is not signed in; run: codex login")
    mode = _codex_login_mode((proc.stdout or "") + " " + (proc.stderr or ""))
    return _r(check_id, CheckStatus.PASSED, f"judge 'codex' is configured and the Codex CLI is signed in ({mode})")


def check_judge(ctx: _Context) -> list[CheckResult]:
    check_id = "doctor.judge"
    cfg = ctx.cfg
    if cfg is None:
        return [_r(check_id, CheckStatus.SKIPPED, "configuration is invalid; the judge is unknown")]
    reason = unavailable_reason(cfg)
    if reason:
        return [_r(check_id, CheckStatus.FAILED, f"judge '{cfg.judge}' cannot run: {reason}")]
    if cfg.judge == "claude":
        if not ctx.which("claude"):
            return [_r(check_id, CheckStatus.FAILED,
                       f"judge 'claude' needs the claude CLI; run: {INSTALL_HINTS['claude']}")]
        return [_r(check_id, CheckStatus.PASSED, "judge 'claude' is configured and the claude CLI is on PATH")]
    if cfg.judge == "codex":
        return [_check_codex_judge(ctx)]
    model = parse_local_model(cfg.models_local) or ""
    probe = ctx.probe()
    if isinstance(probe, OllamaError):
        hint = f"; run: {probe.hint}" if probe.hint else ""
        return [_r(check_id, CheckStatus.FAILED, f"judge 'ollama' needs a reachable Ollama: {probe}{hint}")]
    names = {m["name"] for m in probe[1]}
    if model not in names and f"{model}:latest" not in names:
        return [_r(check_id, CheckStatus.FAILED, f"judge model '{model}' is not pulled; run: ollama pull {model}")]
    return [_r(check_id, CheckStatus.PASSED, f"judge 'ollama' with model '{model}' is reachable and pulled")]


def _catalog() -> list[dict]:
    return json.loads(CATALOG.read_text(encoding="utf-8"))


def check_ollama(ctx: _Context) -> list[CheckResult]:
    check_id = "doctor.ollama"
    cfg = ctx.cfg
    if cfg is None:
        return [_r(check_id, CheckStatus.SKIPPED, "configuration is invalid; the Ollama settings are unknown")]
    host = cfg.ollama_host
    remote = _remote_http(cfg)
    if remote and cfg.sensitive_tasks == "local":
        return [_r(check_id, CheckStatus.ERROR,
                   f"sensitive_tasks is local but models.ollama_host {host} is not local and not https://; "
                   "sensitive data would travel unencrypted: use a local host or an https:// host", host)]
    warning = (f"warning: {host} is not local and not https://, traffic is unencrypted; " if remote else "")
    probe = ctx.probe()
    if isinstance(probe, OllamaError):
        hint = f"; run: {probe.hint}" if probe.hint else ""
        status = CheckStatus.FAILED if _ollama_needed(cfg) else CheckStatus.SKIPPED
        return [_r(check_id, status, f"{warning}Ollama at {host} is not reachable: {probe}{hint}", host)]
    version, pulled = probe
    names = ", ".join(m["name"] for m in pulled) or "none"
    try:
        catalog = _catalog()
        model, why = recommend_model(ctx.hardware(), pulled, catalog)
        suggestion = f"suggested model: {model} ({why})" if model else f"no model suggested: {why}"
    except Exception as exc:  # noqa: BLE001 - the suggestion is a bonus; never fail the row for it
        suggestion = f"no model suggestion ({type(exc).__name__}: {exc})"
    message = f"{warning}Ollama {version} at {host}; pulled models: {names}; {suggestion}"
    return [_r(check_id, CheckStatus.UNVERIFIED if remote else CheckStatus.PASSED, message, host)]


def check_privacy_full(ctx: _Context) -> list[CheckResult]:
    check_id = "doctor.privacy.full"
    cfg = ctx.cfg
    if cfg is None:
        return [_r(check_id, CheckStatus.SKIPPED, "configuration is invalid; the privacy level is unknown")]
    if cfg.privacy_level != "full":
        return [_r(check_id, CheckStatus.SKIPPED, f"privacy.level is '{cfg.privacy_level}'; the NER worker is only needed for 'full'")]
    try:
        SubprocessNer(run=ctx.run)(NER_PROBE_TEXT)  # offline: allow_download stays False
    except NerUnavailable as exc:
        hint = f" {exc.hint}." if exc.hint else ""
        return [_r(check_id, CheckStatus.FAILED,
                   f"the NER worker cannot run offline: {exc.reason}.{hint} Download size: about {exc.size_mb} MB "
                   "(plus the package); nothing was downloaded")]
    return [_r(check_id, CheckStatus.PASSED, "the NER worker runs offline (package and model are cached)")]


def check_whisper(ctx: _Context) -> list[CheckResult]:
    check_id = "doctor.media.whisper"
    status = whisper_engine_status()
    if status == "ok":
        return [_r(check_id, CheckStatus.PASSED, "faster-whisper is installed and loads (model cache not checked)")]
    if status == "unloadable":
        return [_r(check_id, CheckStatus.FAILED,
                   "faster-whisper is installed but a native library will not load (Windows Application Control "
                   "or a missing library); downloading a model cannot fix this")]
    return [_r(check_id, CheckStatus.SKIPPED,
               "faster-whisper is not installed (optional, only for audio and video import); nothing was installed")]


DIAGRAM_PLUGIN = "diagram@zavisha"  # marketplace-qualified: a `diagram` plugin of another marketplace does not count


def check_diagram_pictures(ctx: _Context) -> list[CheckResult]:
    """Pictures of diagrams: a renderer is found and diagrams.pictures is set (only with the diagram plugin
    installed; nothing is rendered or installed)."""
    check_id = "doctor.diagram.pictures"
    if ctx.cfg is None:
        return [_r(check_id, CheckStatus.SKIPPED, "configuration is invalid; diagrams.pictures is unknown")]
    listing = ctx.plugins()
    if isinstance(listing, CheckResult) or not plugin_installed(listing, DIAGRAM_PLUGIN):
        why = listing.message if isinstance(listing, CheckResult) else "the diagram plugin is not installed"
        return [_r(check_id, CheckStatus.SKIPPED, f"{why}; pictures of diagrams are optional")]
    pictures = ctx.cfg.diagram_pictures
    return [pictures_check(pictures, find_renderer(pictures, which=ctx.which), check_id)]


def check_diagram_sections(ctx: _Context) -> list[CheckResult]:
    """Diagram sections of host artifacts: the value of diagrams.sections (only with the diagram plugin installed)."""
    check_id = "doctor.diagram.sections"
    if ctx.cfg is None:
        return [_r(check_id, CheckStatus.SKIPPED, "configuration is invalid; diagrams.sections is unknown")]
    listing = ctx.plugins()
    if isinstance(listing, CheckResult) or not plugin_installed(listing, DIAGRAM_PLUGIN):
        why = listing.message if isinstance(listing, CheckResult) else "the diagram plugin is not installed"
        return [_r(check_id, CheckStatus.SKIPPED, f"{why}; diagram sections are optional")]
    value = ctx.cfg.diagram_sections
    if value == "off":
        return [_r(check_id, CheckStatus.SKIPPED, "diagrams.sections is off; host artifacts get no diagram sections")]
    if value is None:
        return [_r(check_id, CheckStatus.PASSED, "diagrams.sections is not set (behaves as suggested)")]
    return [_r(check_id, CheckStatus.PASSED, f"diagrams.sections is {value}")]


PROTOTYPE_PLUGIN = "prototype@zavisha"


def check_prototype(ctx: _Context) -> list[CheckResult]:
    """What the prototype plugin uses, as information only: never `failed`, so a project that builds a real
    application is never told that something is wrong (nothing is started or installed)."""
    ids = ("doctor.prototype.browser", "doctor.prototype.analyst", "doctor.prototype.publishing",
           "doctor.prototype.published")
    listing = ctx.plugins()
    if isinstance(listing, CheckResult) or not plugin_installed(listing, PROTOTYPE_PLUGIN):
        why = listing.message if isinstance(listing, CheckResult) else "the prototype plugin is not installed"
        return [_r(i, CheckStatus.SKIPPED, why) for i in ids]
    browsers = find_browsers(which=ctx.which)
    analyst = plugin_installed(listing, "analyst@zavisha")
    return [
        _r(ids[0], CheckStatus.PASSED, f"screen pictures for /prototype:debrief: {browsers[0]}") if browsers else
        _r(ids[0], CheckStatus.SKIPPED, "no Chrome or Edge found (optional); /prototype:debrief then asks for "
           "pictures saved by hand"),
        _r(ids[1], CheckStatus.PASSED, "/prototype:debrief hands over to the analyst skills") if analyst else
        _r(ids[1], CheckStatus.SKIPPED, "the analyst plugin is not installed (optional); /prototype:debrief stops at "
           "the findings"),
        _r(ids[2], CheckStatus.PASSED, "npx found; /prototype:share can publish behind a password (the user signs in to "
           "Cloudflare)") if ctx.which("npx") else
        _r(ids[2], CheckStatus.SKIPPED, f"npx not found (optional, only to publish a prototype); to install: "
           f"{INSTALL_HINTS['npx']}"),
        _published_prototypes(ctx.root, ids[3]),
    ]


def _published_prototypes(root: Path, check_id: str) -> CheckResult:
    """The projects the record of this branch calls live (the file only; no address is contacted)."""
    path = root / "prototype" / "deployments.yml"
    if not path.is_file():
        return _r(check_id, CheckStatus.SKIPPED, "no published prototype is recorded on this branch")
    try:
        entries = yaml.safe_load(path.read_text(encoding="utf-8"))["projects"]
        live = [f"{e['project']} ({e.get('url') or 'empty'})" for e in entries if e.get("state") != "taken-down"]
    except (OSError, ValueError, KeyError, TypeError, AttributeError, yaml.YAMLError):
        return _r(check_id, CheckStatus.SKIPPED, "prototype/deployments.yml cannot be read", path.as_posix())
    if not live:
        return _r(check_id, CheckStatus.PASSED, "every recorded prototype is taken down", path.as_posix())
    return _r(check_id, CheckStatus.PASSED, "still online: " + ", ".join(live) + "; take down with /prototype:share when "
              "the demo is over", path.as_posix())


def check_code_review(ctx: _Context) -> list[CheckResult]:
    found = ctx.cc_review()
    if isinstance(found, str):
        return [_r("doctor.code-review", CheckStatus.PASSED, "cc-review plugin, jq and the other tools it needs are available")]
    return [_r("doctor.code-review", found.status, found.message)]


def check_drift(ctx: _Context) -> list[CheckResult]:
    """Managed files that differ from the plugin templates (via `plan_upgrade`); the fix is /zavisha:upgrade."""
    check_id = "doctor.drift"
    if ctx.cfg is None or not (ctx.root / ".zavisha" / "config.yml").is_file():
        return [_r(check_id, CheckStatus.SKIPPED, "no valid .zavisha/config.yml (see doctor.config); "
                   "nothing to compare with the templates")]
    if ctx.templates_dir is None or not (ctx.templates_dir / "project").is_dir():
        return [_r(check_id, CheckStatus.SKIPPED, "plugin templates not found next to this install; drift not checked")]
    changes, notes = plan_upgrade(ctx.root, ctx.templates_dir)
    problems = [r for r in notes if r.status is CheckStatus.ERROR]
    problems += [_r("doctor.drift", CheckStatus.ERROR, f"{c.reason}", c.path.as_posix())
                 for c in changes if c.action == "error"]
    if problems:
        return [_r(check_id, CheckStatus.ERROR, f"cannot compare with the templates: {problems[0].message}",
                   problems[0].location)]
    pending = actionable(changes)
    sections = sum(1 for r in notes if r.check_id == "upgrade.knowledge-section")
    extra = f"; {sections} suggested knowledge section(s), see the /zavisha:upgrade preview" if sections else ""
    if pending:
        paths = ", ".join(c.path.as_posix() for c in pending)
        return [_r(check_id, CheckStatus.FAILED,
                   f"{len(pending)} managed file(s) differ from the plugin templates: {paths}; "
                   f"run /zavisha:upgrade{extra}", pending[0].path.as_posix())]
    return [_r(check_id, CheckStatus.PASSED, f"managed files match the plugin templates{extra}")]


def check_publish_config(ctx: _Context) -> list[CheckResult]:
    """The publish destination is configured (config only; no tracker is contacted)."""
    check_id = "doctor.publish.config"
    if ctx.cfg is None:
        return [_r(check_id, CheckStatus.SKIPPED, "configuration is invalid; the publish target is unknown")]
    if ctx.cfg.publish_target == "none":
        return [_r(check_id, CheckStatus.SKIPPED, "publish.target is none; nothing is published")]
    dest = _publish_destination(ctx.cfg)
    if isinstance(dest, CheckResult):
        return [_r(check_id, CheckStatus.FAILED, f"{dest.message}; run: {_PUBLISH_SETUP}")]
    return [_r(check_id, CheckStatus.PASSED, f"publish destination for {dest.target} is configured")]


def check_publish_ledger(ctx: _Context) -> list[CheckResult]:
    """The publish ledger is readable and holds no unconfirmed write (the file only; no tracker is contacted)."""
    check_id = "doctor.publish.ledger"
    if ctx.cfg is None or ctx.cfg.publish_target == "none":
        return [_r(check_id, CheckStatus.SKIPPED, "publish.target is none or unknown; no ledger to check")]
    ledger = _load_ledger(ctx.root)
    if isinstance(ledger, CheckResult):
        return [_r(check_id, CheckStatus.ERROR, ledger.message, ledger.location)]
    mine = ledger.for_target(ctx.cfg.publish_target)
    pending = [e for e in mine.values() if e.state in ("in_flight", "unverified")]
    if pending:
        return [_r(check_id, CheckStatus.FAILED,
                   f"{len(pending)} publish entr{'y' if len(pending) == 1 else 'ies'} for {ctx.cfg.publish_target} "
                   f"in state in_flight or unverified; run /publish:publish status")]
    if not mine:
        return [_r(check_id, CheckStatus.PASSED, "no publishes yet")]
    return [_r(check_id, CheckStatus.PASSED, f"{len(mine)} published unit(s) recorded, none unconfirmed")]


def check_publish_guard_python(ctx: _Context) -> list[CheckResult]:
    """The tracker guard hook runs `python`: it must resolve on PATH and start (the Windows Store alias does not)."""
    check_id = "doctor.publish.guard_python"
    if ctx.cfg is None or ctx.cfg.publish_target == "none":
        return [_r(check_id, CheckStatus.SKIPPED, "publish.target is none or unknown; the tracker guard is not needed")]
    exe = ctx.which("python")
    if not exe:
        return [_r(check_id, CheckStatus.FAILED,
                   f"python is not on PATH; the publish tracker guard hook needs it; run: {GUARD_PYTHON_FIX}")]
    try:
        proc = ctx.run([exe, "-c", "import sys"], cwd=ctx.root, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=GUARD_PYTHON_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        return [_r(check_id, CheckStatus.UNVERIFIED,
                   f"`python -c \"import sys\"` timed out after {GUARD_PYTHON_TIMEOUT_S} s")]
    except OSError as exc:
        return [_r(check_id, CheckStatus.FAILED,
                   f"python at {exe} cannot be started ({exc}); the publish tracker guard hook needs it; "
                   f"run: {GUARD_PYTHON_FIX}")]
    if proc.returncode == WINDOWS_STORE_ALIAS_EXIT:
        return [_r(check_id, CheckStatus.FAILED,
                   f"python at {exe} is the Windows Store App Execution Alias (exit 9009), not Python; "
                   f"the publish tracker guard hook needs a real python; run: {GUARD_PYTHON_ALIAS_FIX}")]
    if proc.returncode != 0:
        return [_r(check_id, CheckStatus.FAILED,
                   f"`python -c \"import sys\"` exited with code {proc.returncode}; the publish tracker guard hook "
                   f"needs a working python; run: {GUARD_PYTHON_FIX}")]
    return [_r(check_id, CheckStatus.PASSED, f"python at {exe} runs; the publish tracker guard hook can start")]


CHECKS: tuple[tuple[str, Callable[[_Context], list[CheckResult]]], ...] = (
    ("doctor.config", check_config),
    ("doctor.tool", check_tools),
    ("doctor.engine.version", check_engine_version),
    ("doctor.engine.conflict", check_engine_conflict),
    ("doctor.judge", check_judge),
    ("doctor.ollama", check_ollama),
    ("doctor.privacy.full", check_privacy_full),
    ("doctor.media.whisper", check_whisper),
    ("doctor.diagram.pictures", check_diagram_pictures),
    ("doctor.diagram.sections", check_diagram_sections),
    ("doctor.prototype", check_prototype),
    ("doctor.code-review", check_code_review),
    ("doctor.drift", check_drift),
    ("doctor.publish.config", check_publish_config),
    ("doctor.publish.ledger", check_publish_ledger),
    ("doctor.publish.guard_python", check_publish_guard_python),
)


def run_doctor(root: Path, *, which: Callable = shutil.which, run: Callable = run_bounded,
               ollama: OllamaClient | None = None, hw: Hardware | None = None,
               templates_dir: Path | None = None) -> list[CheckResult]:
    """All doctor checks for the project at `root`; read-only, never raises."""
    ctx = _Context(Path(root), which, run, ollama, hw, templates_dir)
    results: list[CheckResult] = []
    for check_id, check in CHECKS:
        try:
            results += check(ctx)
        except Exception as exc:  # noqa: BLE001 - doctor never raises; the check becomes an error row
            results.append(_r(check_id, CheckStatus.ERROR, f"the check crashed: {type(exc).__name__}: {exc}"))
    return results


def to_payload(results: list[CheckResult], code: int) -> dict:
    return {"exit_code": code,
            "results": [{"check_id": r.check_id, "status": r.status.value, "message": r.message,
                         "location": r.location} for r in results]}
