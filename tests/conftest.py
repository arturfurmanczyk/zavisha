"""Shared test safety nets."""
import pytest

from fakes.project import init_zavisha


@pytest.fixture(autouse=True)
def no_real_ner_worker(monkeypatch):
    """The real GLiNER2 worker (`uv run --with gliner2`) must never start in a test: it could download a model.

    A test that needs NER passes a fake `run` or a fake model; the real-model test is opt-in through
    ZAVISHA_TEST_GLINER and replaces this guard itself."""
    from zavisha_core import ner

    def refuse(*args, **kwargs):
        pytest.fail("a test tried to start the real NER worker; pass a fake run or ner_factory")

    monkeypatch.setattr(ner, "run_bounded", refuse)


@pytest.fixture
def zavisha_project(tmp_path, monkeypatch):
    """An initialised project in tmp_path, named by CLAUDE_PROJECT_DIR as Claude Code does for hooks."""
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    return init_zavisha(tmp_path)
