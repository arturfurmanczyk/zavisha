from pathlib import Path

import pytest

from zavisha_core.config import ConfigError, load_config


def write(root: Path, text: str) -> None:
    d = root / ".zavisha"
    d.mkdir()
    (d / "config.yml").write_text(text, encoding="utf-8")


def test_defaults_when_no_file(tmp_path):
    c = load_config(tmp_path)
    assert (c.language, c.publish_language, c.spec_engine, c.work_model) == ("en", "en", "openspec", "ai-native")
    assert (c.question_mode, c.privacy_level, c.privacy_mode) == ("defaults", "rules", "ask")
    assert (c.judge, c.gate_path_default, c.publish_target) == ("claude", "short", "none")
    assert (c.models_local, c.sensitive_tasks, c.vtr) == (None, "cloud", False)


def test_publish_language_defaults_to_language(tmp_path):
    write(tmp_path, "language: pl\n")
    c = load_config(tmp_path)
    assert c.language == "pl" and c.publish_language == "pl"


def test_nested_mapping(tmp_path):
    write(tmp_path, "privacy: {level: full, mode: never, dictionary: {persons: [x]}}\n"
                    "gates: {judge_model: codex, path_default: full}\n"
                    "publish: {target: clickup, field_map: {a: b}}\n"
                    "models: {local: llama3, sensitive_tasks: local}\nvtr: true\n")
    c = load_config(tmp_path)
    assert (c.privacy_level, c.privacy_mode, c.judge, c.gate_path_default) == ("full", "never", "codex", "full")
    assert (c.publish_target, c.models_local, c.sensitive_tasks, c.vtr) == ("clickup", "llama3", "local", True)


def test_privacy_dictionary_defaults_and_values(tmp_path):
    assert load_config(tmp_path).privacy_dictionary == {"allow_terms": [], "allow_persons": [], "persons": []}
    write(tmp_path, "privacy: {dictionary: {persons: [Jan Kowalski], allow_terms: [Acme]}}\n")
    c = load_config(tmp_path)
    assert c.privacy_dictionary == {"allow_terms": ["Acme"], "allow_persons": [], "persons": ["Jan Kowalski"]}


def test_privacy_dictionary_rejects_unknown_list_and_non_strings(tmp_path):
    write(tmp_path, "privacy: {dictionary: {people: [x]}}\n")
    with pytest.raises(ConfigError, match="people"):
        load_config(tmp_path)
    (tmp_path / ".zavisha" / "config.yml").write_text("privacy: {dictionary: {persons: [1]}}\n", encoding="utf-8")
    with pytest.raises(ConfigError, match=r"privacy\.dictionary\.persons"):
        load_config(tmp_path)


def test_invalid_enum_raises(tmp_path):
    write(tmp_path, "privacy: {level: max}\n")
    with pytest.raises(ConfigError, match=r"privacy\.level"):
        load_config(tmp_path)


def test_unknown_key_raises(tmp_path):
    write(tmp_path, "bogus: 1\n")
    with pytest.raises(ConfigError, match="bogus"):
        load_config(tmp_path)


def test_unknown_nested_key_raises(tmp_path):
    write(tmp_path, "privacy: {nope: 1}\n")
    with pytest.raises(ConfigError, match="nope"):
        load_config(tmp_path)


def test_language_without_dictionary_loads_with_basic_support(tmp_path):
    from zavisha_core.config import language_support

    write(tmp_path, "language: de\npublish_language: es\n")
    c = load_config(tmp_path)
    assert (c.language, c.publish_language) == ("de", "es")
    assert language_support("de") == "basic"
    assert language_support("en") == "full" and language_support("pl") == "full"


def test_conversation_language_defaults_to_auto(tmp_path):
    assert load_config(tmp_path).conversation_language == "auto"
    write(tmp_path, "conversation_language: pl\n")
    assert load_config(tmp_path).conversation_language == "pl"


@pytest.mark.parametrize("value", ["English", "../x", "AUTO", "pl_PL"])
def test_conversation_language_pattern(tmp_path, value):
    write(tmp_path, f"conversation_language: '{value}'\n")
    with pytest.raises(ConfigError, match="conversation_language"):
        load_config(tmp_path)


def test_invalid_yaml_raises(tmp_path):
    write(tmp_path, "a: [\n")
    with pytest.raises(ConfigError):
        load_config(tmp_path)


def test_custom_i18n_dir(tmp_path):
    i18n = tmp_path / "i"
    i18n.mkdir()
    (i18n / "xx.yml").write_text("sections: {}\nterms: {}\n", encoding="utf-8")
    write(tmp_path, "language: xx\n")
    assert load_config(tmp_path, i18n_dir=i18n).language == "xx"


@pytest.mark.parametrize("key", ["language", "publish_language"])
@pytest.mark.parametrize("value", ["../x", "a/b", "P", "plxx"])
def test_language_pattern_blocks_path_probing(tmp_path, key, value):
    i18n = tmp_path / "i18n"
    i18n.mkdir()
    (tmp_path / "x.yml").write_text("sections: {}\nterms: {}\n", encoding="utf-8")  # reachable via ../x
    write(tmp_path, f"{key}: '{value}'\n")
    with pytest.raises(ConfigError, match=key):
        load_config(tmp_path, i18n_dir=i18n)


def test_tiers_default_when_missing(tmp_path):
    from zavisha_core.profiles import DEFAULT_TIERS

    assert load_config(tmp_path).model_tiers == DEFAULT_TIERS
    write(tmp_path, "language: en\n")
    assert load_config(tmp_path).model_tiers == DEFAULT_TIERS


def test_tiers_partial_merge(tmp_path):
    from zavisha_core.profiles import DEFAULT_TIERS

    write(tmp_path, "models: {tiers: {build: opus}}\n")
    tiers = load_config(tmp_path).model_tiers
    assert tiers["build"] == "opus"
    assert {k: v for k, v in tiers.items() if k != "build"} == {
        k: v for k, v in DEFAULT_TIERS.items() if k != "build"
    }


def test_tiers_full_model_id_accepted(tmp_path):
    write(tmp_path, "models: {tiers: {review_final: claude-opus-5-5}}\n")
    assert load_config(tmp_path).model_tiers["review_final"] == "claude-opus-5-5"


def test_tiers_invalid_value_names_key(tmp_path):
    write(tmp_path, "models: {tiers: {build: gpt-5}}\n")
    with pytest.raises(ConfigError, match=r"models\.tiers\.build"):
        load_config(tmp_path)


def test_subagents_flag(tmp_path):
    assert load_config(tmp_path).subagents is True
    write(tmp_path, "models: {subagents: false}\n")
    assert load_config(tmp_path).subagents is False


def test_unquoted_off_level_loads_as_off(tmp_path):
    write(tmp_path, "privacy:\n  level: off\n")  # YAML 1.1 reads a bare off as false
    assert load_config(tmp_path).privacy_level == "off"


def test_config_media_defaults_and_invalid(tmp_path):
    import json

    from zavisha_core.media import WHISPER_SIZES_MB

    c = load_config(tmp_path)
    assert (c.whisper_model, c.media_device) == ("small", "auto")
    write(tmp_path, "media: {whisper_model: tiny, device: cpu}\n")
    c = load_config(tmp_path)
    assert (c.whisper_model, c.media_device) == ("tiny", "cpu")
    schema = json.loads((Path(__file__).resolve().parents[1] / "core" / "zavisha_core" / "config_schema.json")
                        .read_text(encoding="utf-8"))
    media = schema["properties"]["media"]["properties"]
    assert sorted(media["whisper_model"]["enum"]) == sorted(WHISPER_SIZES_MB)
    assert media["device"]["enum"] == ["auto", "cpu", "cuda"]
    for bad, key in (("media: {whisper_model: huge}\n", r"media\.whisper_model"),
                     ("media: {device: tpu}\n", r"media\.device"),
                     ("media: {gpu: true}\n", r"media\.gpu")):
        (tmp_path / ".zavisha" / "config.yml").write_text(bad, encoding="utf-8")
        with pytest.raises(ConfigError, match=key):
            load_config(tmp_path)


def test_config_ollama_host_validation(tmp_path):
    assert load_config(tmp_path).ollama_host == "http://localhost:11434"
    write(tmp_path, "models:\n  ollama_host: http://10.0.0.5:11434\n")
    assert load_config(tmp_path).ollama_host == "http://10.0.0.5:11434"
    (tmp_path / ".zavisha" / "config.yml").write_text("models:\n  ollama_host: ftp://x\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="ollama_host"):
        load_config(tmp_path)


def test_config_publish_keys_validated(tmp_path):
    write(tmp_path, "publish: {target: jira, jira: {cloud_id: abc, project_key: abc}}\n")
    with pytest.raises(ConfigError, match="publish.jira.project_key"):
        load_config(tmp_path)
    (tmp_path / ".zavisha" / "config.yml").write_text(
        "publish: {target: clickup, clickup: {list_id: 'x1'}}\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="publish.clickup.list_id"):
        load_config(tmp_path)


def test_publish_block_is_loaded(tmp_path):
    write(tmp_path, "publish: {target: clickup, clickup: {list_id: '901'}, field_map: {identity: f1}}\n")
    assert load_config(tmp_path).publish["clickup"]["list_id"] == "901"


def test_config_schema_accepts_diagrams_pictures(tmp_path):
    assert load_config(tmp_path).diagram_pictures is None  # missing key behaves as auto
    write(tmp_path, "diagrams:\n  pictures: auto\n")
    assert load_config(tmp_path).diagram_pictures == "auto"
    for text in ('diagrams:\n  pictures: "off"\n', "diagrams:\n  pictures: off\n"):  # bare off is YAML false
        (tmp_path / ".zavisha" / "config.yml").write_text(text, encoding="utf-8")
        assert load_config(tmp_path).diagram_pictures == "off"
    (tmp_path / ".zavisha" / "config.yml").write_text("diagrams: {}\n", encoding="utf-8")
    assert load_config(tmp_path).diagram_pictures is None
    for bad, key in (("diagrams: {pictures: always}\n", r"diagrams\.pictures"),
                     ("diagrams: {renderer: drawio}\n", r"diagrams\.renderer")):
        (tmp_path / ".zavisha" / "config.yml").write_text(bad, encoding="utf-8")
        with pytest.raises(ConfigError, match=key):
            load_config(tmp_path)


def test_sections_default_is_suggested(tmp_path):
    from zavisha_core.diagram_pictures import sections_mode
    assert load_config(tmp_path).diagram_sections is None  # no file: no key
    assert sections_mode(tmp_path) == "suggested"
    write(tmp_path, "diagrams:\n  pictures: auto\n")
    assert load_config(tmp_path).diagram_sections is None
    assert sections_mode(tmp_path) == "suggested"
    for text, want in (("diagrams:\n  sections: required\n", "required"),
                       ("diagrams:\n  sections: suggested\n", "suggested"),
                       ('diagrams:\n  sections: "off"\n', "off"),
                       ("diagrams:\n  sections: off\n", "off")):  # bare off is YAML false
        (tmp_path / ".zavisha" / "config.yml").write_text(text, encoding="utf-8")
        assert load_config(tmp_path).diagram_sections == want
        assert sections_mode(tmp_path) == want


def test_sections_invalid_value_is_config_error(tmp_path):
    from zavisha_core.diagram_pictures import sections_mode
    write(tmp_path, "diagrams: {sections: always}\n")
    with pytest.raises(ConfigError, match=r"diagrams\.sections"):
        load_config(tmp_path)
    assert sections_mode(tmp_path) == "suggested"  # an invalid config never turns sections off or on


def test_legal_keys_defaults_and_validation(tmp_path):
    c = load_config(tmp_path)
    assert (c.legal_extra_areas, c.legal_provision_max_age_days) == ([], 90)
    write(tmp_path, "legal:\n  extra_areas:\n    - {id: pharmacy, look_for: leki}\n  provision_max_age_days: 30\n")
    c = load_config(tmp_path)
    assert c.legal_extra_areas == [{"id": "pharmacy", "look_for": "leki"}] and c.legal_provision_max_age_days == 30
    for bad, key in (("legal: {provision_max_age_days: 0}\n", r"legal\.provision_max_age_days"),
                     ("legal: {extra_areas: [{id: Bad_Id, look_for: x}]}\n", r"legal\.extra_areas\.0\.id"),
                     ("legal: {extra_areas: [{id: ai, look_for: x}]}\n", r"legal\.extra_areas\.0\.id"),
                     ("legal: {extra_areas: [{id: pharmacy}]}\n", "look_for")):
        (tmp_path / ".zavisha" / "config.yml").write_text(bad, encoding="utf-8")
        with pytest.raises(ConfigError, match=key):
            load_config(tmp_path)


def test_flags_gate_defaults_and_validation(tmp_path):
    assert load_config(tmp_path).flags_gate == "warn"
    write(tmp_path, "flags: {gate: block}\n")
    assert load_config(tmp_path).flags_gate == "block"
    (tmp_path / ".zavisha" / "config.yml").write_text("flags: {gate: strict}\n", encoding="utf-8")
    with pytest.raises(ConfigError, match=r"flags\.gate"):
        load_config(tmp_path)
    (tmp_path / ".zavisha" / "config.yml").write_text("flags: {other: 1}\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="other"):
        load_config(tmp_path)
