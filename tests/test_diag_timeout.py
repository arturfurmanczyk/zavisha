"""Z5: the timeout of the local judge can be set and the message names the key."""
import pytest

from zavisha_core.config import load_config
from zavisha_core.judge import get_judge
from zavisha_core.ollama import OllamaClient, OllamaError


def _project(root, models: str):
    folder = root / ".zavisha"
    folder.mkdir()
    (folder / "config.yml").write_text(
        f"models: {models}\ngates: {{judge_model: ollama}}\n", encoding="utf-8"
    )
    return root


def test_z5_timeout_comes_from_config(tmp_path):
    root = _project(tmp_path, '{ollama_timeout_s: 600, local: "ollama:x"}')
    assert get_judge(load_config(root)).client.timeout == 600


def test_z5_default_stays_120(tmp_path):
    root = _project(tmp_path, '{local: "ollama:x"}')
    assert get_judge(load_config(root)).client.timeout == 120


def test_z5_message_names_the_key():
    def raiser(*args):
        raise TimeoutError

    client = OllamaClient("http://localhost:11434", http=raiser)
    with pytest.raises(OllamaError) as caught:
        client.version()
    assert "models.ollama_timeout_s" in caught.value.hint
