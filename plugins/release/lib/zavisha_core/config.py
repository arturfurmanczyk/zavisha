from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator

from .estimate_people import CATALOG, NAME_RE, SPEC_ID
from .paths import DEFAULT_I18N_DIR
from .profiles import DEFAULT_TIERS, PHASED_PROFILES

_SCHEMA_PATH = Path(__file__).parent / "config_schema.json"
PRIVACY_DICTIONARY_KEYS = ("allow_terms", "allow_persons", "persons")
# the legal areas every project has; `legal.extra_areas` only adds to them
LEGAL_BASE_AREAS = ("personal-data", "ai", "consumers", "contracts-and-licences", "copyright", "accessibility",
                    "sector", "electronic-messages", "tax-and-invoicing", "cybersecurity")


class ConfigError(ValueError):
    """Invalid project configuration; the message names the offending key."""


@dataclass
class WorkshopConfig:
    language: str = "en"
    publish_language: str = "en"
    conversation_language: str = "auto"
    spec_engine: str = "openspec"
    work_model: str = "ai-native"
    question_mode: str = "defaults"
    privacy_level: str = "rules"
    privacy_mode: str = "ask"
    privacy_dictionary: dict[str, list[str]] = field(
        default_factory=lambda: {k: [] for k in PRIVACY_DICTIONARY_KEYS}
    )
    judge: str = "claude"
    gate_path_default: str = "short"
    publish_target: str = "none"
    publish: dict = field(default_factory=dict)
    models_local: str | None = None
    codex_model: str | None = None
    ollama_host: str = "http://localhost:11434"
    ollama_timeout_s: int = 120
    sensitive_tasks: str = "cloud"
    vtr: bool = False
    model_tiers: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_TIERS))
    subagents: bool = True
    phased: bool = False
    whisper_model: str = "small"
    media_device: str = "auto"
    diagram_pictures: str | None = None  # None: no key, behaves as auto
    diagram_sections: str | None = None  # None: no key, behaves as suggested
    flags_gate: str = "warn"
    legal_extra_areas: list[dict] = field(default_factory=list)
    legal_provision_max_age_days: int = 90
    estimate_extra_specialisations: list[dict] = field(default_factory=list)


def _dotted(path) -> str:
    return ".".join(str(p) for p in path)


def _validate(data: dict) -> None:
    schema = json.loads(_SCHEMA_PATH.read_text(encoding="utf-8"))
    errors = sorted(
        Draft202012Validator(schema).iter_errors(data), key=lambda e: [str(p) for p in e.absolute_path]
    )
    if not errors:
        seen = set(LEGAL_BASE_AREAS)
        for n, area in enumerate((data.get("legal") or {}).get("extra_areas") or []):
            if area["id"] in seen:
                raise ConfigError(f"invalid config key 'legal.extra_areas.{n}.id': '{area['id']}' is already an area")
            seen.add(area["id"])
        codes = {code for code, _, _ in CATALOG}
        for n, item in enumerate((data.get("estimate") or {}).get("extra_specialisations") or []):
            key = f"estimate.extra_specialisations.{n}"
            # the schema's `$` also matches before a final line break
            if not re.fullmatch(SPEC_ID, item["id"]):
                raise ConfigError(f"invalid config key '{key}.id': not a specialisation code")
            if not NAME_RE.fullmatch(item["name"]):
                raise ConfigError(f"invalid config key '{key}.name': control characters are not allowed")
            if item["id"] in codes:
                raise ConfigError(f"invalid config key '{key}.id': '{item['id']}' is already a specialisation")
            codes.add(item["id"])
        return
    err = errors[0]
    key = _dotted(err.absolute_path)
    if err.validator == "additionalProperties":
        # message: "Additional properties are not allowed ('x' was unexpected)"
        key = _dotted([*err.absolute_path, _unexpected(err)])
    raise ConfigError(f"invalid config key '{key}': {err.message}")


def validate_config(data: object) -> None:
    """Validate a nested config dict (shape of config.yml) against the schema; raise ConfigError."""
    if not isinstance(data, dict):
        raise ConfigError("config must be a mapping at top level")
    _validate(data)


def normalize_config(data: dict) -> dict:
    """Read a bare YAML 1.1 `off` (loaded as false) as the string "off" where the schema expects it; in place."""
    for key, sub in (("privacy", "level"), ("diagrams", "pictures"), ("diagrams", "sections")):
        block = data.get(key)
        if isinstance(block, dict) and block.get(sub) is False:
            block[sub] = "off"
    return data


def _unexpected(err) -> str:
    props = set(err.schema.get("properties", {}))
    extra = sorted(k for k in err.instance if k not in props)
    return extra[0]


def language_support(lang: str, i18n_dir: Path = DEFAULT_I18N_DIR) -> str:
    """'full' for English and every language with a dictionary in i18n_dir, else 'basic'.

    Full support means translated headings and terms and a vague-word list for the gate.
    Basic support: content is written in that language, headings and terms stay English and the
    vague-word check is reported as unverified. Call only with a value the schema accepted.
    """
    return "full" if lang == "en" or (Path(i18n_dir) / f"{lang}.yml").is_file() else "basic"


def project_language(path: Path) -> str:
    """The content language (`language`) of the project holding `path` (a project root, or a file or folder in it):
    the nearest `.zavisha/config.yml` at or above it. "en" when there is none or it cannot be read, so a file
    write never fails on the config."""
    path = Path(path).resolve()
    for folder in (path, *path.parents):
        if (folder / ".zavisha" / "config.yml").is_file():
            try:
                return load_config(folder).language
            except (ConfigError, OSError, UnicodeDecodeError):
                return "en"
    return "en"


def load_config(project_root: Path, i18n_dir: Path = DEFAULT_I18N_DIR) -> WorkshopConfig:
    path = Path(project_root) / ".zavisha" / "config.yml"
    if not path.is_file():
        return WorkshopConfig()
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(f"config is not valid YAML: {exc}") from exc
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ConfigError("config must be a mapping at top level")
    normalize_config(data)  # YAML 1.1 reads a bare off as false
    _validate(data)

    language = data.get("language", "en")
    publish_language = data.get("publish_language", language)

    privacy = data.get("privacy") or {}
    gates = data.get("gates") or {}
    publish = data.get("publish") or {}
    models = data.get("models") or {}
    media = data.get("media") or {}
    diagrams = data.get("diagrams") or {}
    flags = data.get("flags") or {}
    dictionary = privacy.get("dictionary") or {}
    legal = data.get("legal") or {}
    estimate = data.get("estimate") or {}
    d = WorkshopConfig()
    return WorkshopConfig(
        language=language,
        publish_language=publish_language,
        conversation_language=data.get("conversation_language", d.conversation_language),
        spec_engine=data.get("spec_engine", d.spec_engine),
        work_model=data.get("work_model", d.work_model),
        question_mode=data.get("question_mode", d.question_mode),
        privacy_level=privacy.get("level", d.privacy_level),
        privacy_mode=privacy.get("mode", d.privacy_mode),
        privacy_dictionary={k: list(dictionary.get(k) or []) for k in PRIVACY_DICTIONARY_KEYS},
        judge=gates.get("judge_model", d.judge),
        gate_path_default=gates.get("path_default", d.gate_path_default),
        publish_target=publish.get("target", d.publish_target),
        publish=dict(publish),
        models_local=models.get("local", d.models_local),
        codex_model=models.get("codex_model", d.codex_model),
        ollama_host=models.get("ollama_host", d.ollama_host),
        ollama_timeout_s=models.get("ollama_timeout_s", d.ollama_timeout_s),
        sensitive_tasks=models.get("sensitive_tasks", d.sensitive_tasks),
        vtr=data.get("vtr", d.vtr),
        model_tiers={**DEFAULT_TIERS, **(models.get("tiers") or {})},
        subagents=models.get("subagents", d.subagents),
        # A config without gates.phased keeps the phased flow its profile always had (AI-Assist) or now has (AI-First).
        phased=gates.get("phased", data.get("work_model", d.work_model) in PHASED_PROFILES),
        whisper_model=media.get("whisper_model", d.whisper_model),
        media_device=media.get("device", d.media_device),
        diagram_pictures=diagrams.get("pictures", d.diagram_pictures),
        diagram_sections=diagrams.get("sections", d.diagram_sections),
        flags_gate=flags.get("gate", d.flags_gate),
        legal_extra_areas=[dict(a) for a in legal.get("extra_areas") or []],
        legal_provision_max_age_days=legal.get("provision_max_age_days", d.legal_provision_max_age_days),
        estimate_extra_specialisations=[dict(s) for s in estimate.get("extra_specialisations") or []],
    )
