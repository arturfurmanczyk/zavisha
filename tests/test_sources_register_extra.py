"""`register` accepts extra manifest fields after `files`, rejecting standard-key collisions."""
from datetime import datetime

import pytest
import yaml

from zavisha_core import sources

NOW = datetime(2026, 12, 22, 10, 0, 0)
STANDARD_KEYS = ["id", "original_name", "sha256", "kind", "date", "privacy_level", "files"]


def _setup(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    original = tmp_path / "page.html"
    original.write_text("<p>hello</p>\n", encoding="utf-8")
    return root, original


def _entries(root):
    data = yaml.safe_load((root / "sources" / "manifest.yml").read_text(encoding="utf-8"))
    return data["sources"]


def test_extra_fields_follow_files(tmp_path):
    root, original = _setup(tmp_path)
    extra = {"url": "https://example.com/a", "read_at": "2026-12-22T10:00:00Z", "capture": "download"}
    source_id = sources.register(root, original, [], "rules", NOW, kind="web", extra=extra)
    assert source_id == "S-001"
    entry = _entries(root)[0]
    assert list(entry.keys()) == STANDARD_KEYS + ["url", "read_at", "capture"]
    assert entry["kind"] == "web"
    assert entry["url"] == "https://example.com/a"
    assert entry["read_at"] == "2026-12-22T10:00:00Z"
    assert entry["capture"] == "download"


def test_without_extra_entry_has_only_standard_keys(tmp_path):
    root, original = _setup(tmp_path)
    sources.register(root, original, [], "rules", NOW)
    entry = _entries(root)[0]
    assert list(entry.keys()) == STANDARD_KEYS


@pytest.mark.parametrize("key", STANDARD_KEYS)
def test_extra_colliding_with_standard_key_writes_nothing(tmp_path, key):
    root, original = _setup(tmp_path)
    with pytest.raises(sources.SourceError) as excinfo:
        sources.register(root, original, [], "rules", NOW, extra={key: "secret-value"})
    assert key in str(excinfo.value)
    assert "secret-value" not in str(excinfo.value)
    assert not (root / "sources").exists()
    assert not (root / "sources" / "manifest.yml").exists()
    assert not (root / "sources" / "manifest.yml.tmp").exists()


def test_collision_keeps_existing_manifest_bytes(tmp_path):
    root, original = _setup(tmp_path)
    sources.register(root, original, [], "rules", NOW)
    manifest = root / "sources" / "manifest.yml"
    before = manifest.read_bytes()
    with pytest.raises(sources.SourceError) as excinfo:
        sources.register(root, original, [], "rules", NOW, extra={"id": "S-999-secret"})
    assert "id" in str(excinfo.value)
    assert "S-999-secret" not in str(excinfo.value)
    assert manifest.read_bytes() == before
    assert not (root / "sources" / "manifest.yml.tmp").exists()


def test_manifest_with_and_without_extra_stays_readable(tmp_path):
    root, original = _setup(tmp_path)
    first = sources.register(root, original, [], "rules", NOW, kind="web",
                             extra={"url": "https://example.com/a"})
    second = sources.register(root, original, [], "rules", NOW)
    assert first == "S-001"
    assert second == "S-002"
    entries = _entries(root)
    assert [entry["id"] for entry in entries] == ["S-001", "S-002"]
    assert list(entries[0].keys()) == STANDARD_KEYS + ["url"]
    assert entries[0]["url"] == "https://example.com/a"
    assert list(entries[1].keys()) == STANDARD_KEYS
