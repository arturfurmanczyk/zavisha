import json
import os
import sys

import pytest

from zavisha_core.config import WorkshopConfig
from zavisha_core.local_llm import (ALLOWED_DIRS, MAX_INPUT_BYTES, MAX_PATHS, MAX_TOTAL_BYTES, read_input,
                                    resolve_input, run_local_task)
from zavisha_core.ollama import OllamaError


def pesel(base: str = "8507151234") -> str:
    s = sum(int(d) * w for d, w in zip(base, (1, 3, 7, 9, 1, 3, 7, 9, 1, 3)))
    return base + str((10 - s % 10) % 10)


PESEL = pesel()
EMAIL = "jan.kowalski@example.com"


class FakeClient:
    def __init__(self, answer="", error=None):
        self.answer, self.error, self.calls = answer, error, []

    def chat(self, model, prompt, json_mode=False):
        self.calls.append((model, prompt))
        if self.error:
            raise self.error
        return self.answer


@pytest.fixture(autouse=True)
def secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("ZAVISHA_SECRETS_DIR", str(tmp_path.parent / (tmp_path.name + "-sec")))


def project(tmp_path, local="ollama:qwen3:8b", sensitive="cloud", host=None, level=None):
    (tmp_path / ".zavisha").mkdir(exist_ok=True)
    lines = ["models:", f"  sensitive_tasks: {sensitive}"]
    if local:
        lines.append(f"  local: {local}")
    if host:
        lines.append(f"  ollama_host: {host}")
    if level:
        lines += ["privacy:", f"  level: {level}"]
    (tmp_path / ".zavisha" / "config.yml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    src = tmp_path / ALLOWED_DIRS[0]
    src.mkdir(exist_ok=True)
    (src / "a.md").write_text("Customer note about the refund.\n", encoding="utf-8")
    return tmp_path


def cfg(sensitive="cloud"):
    return WorkshopConfig(sensitive_tasks=sensitive)


def make_link(target, link):
    """A directory junction on Windows (no privilege needed), a symlink elsewhere; skip when impossible."""
    try:
        if sys.platform == "win32":
            import _winapi
            _winapi.CreateJunction(str(target), str(link))
        else:
            os.symlink(target, link, target_is_directory=True)
    except (OSError, NotImplementedError, ImportError, AttributeError):
        pytest.skip("links cannot be created on this system")


def test_resolve_rejects_traversal_absolute_symlink(tmp_path):
    project(tmp_path)
    (tmp_path / "outside.md").write_text("x", encoding="utf-8")
    ok = resolve_input(tmp_path, "sources/a.md", cfg())
    assert ok.name == "a.md"
    for bad in ("../outside.md", "sources/../outside.md", str(tmp_path / "sources" / "a.md"),
                "/etc/passwd", "C:\\Windows\\win.ini", "outside.md", "other/a.md", "", "sources/missing.md"):
        with pytest.raises(ValueError):
            resolve_input(tmp_path, bad, cfg())
    with pytest.raises(ValueError, match="text file"):
        (tmp_path / "sources" / "b.bin").write_bytes(b"x")
        resolve_input(tmp_path, "sources/b.bin", cfg())
    (tmp_path / "sources" / "big.txt").write_bytes(b"a" * (MAX_INPUT_BYTES + 1))
    with pytest.raises(ValueError, match="larger"):
        resolve_input(tmp_path, "sources/big.txt", cfg())
    link = tmp_path / "sources" / "link.md"
    try:
        os.symlink(tmp_path / "outside.md", link)
    except (OSError, NotImplementedError):
        return  # file links are covered by the junction test below
    with pytest.raises(ValueError, match="outside|not under"):
        resolve_input(tmp_path, "sources/link.md", cfg())


def test_junction_outside_root_refused(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    project(root)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "o.md").write_text("outside", encoding="utf-8")
    make_link(elsewhere, root / "sources" / "jout")
    with pytest.raises(ValueError, match="outside"):
        resolve_input(root, "sources/jout/o.md", cfg("local"))


def test_raw_only_in_local_mode(tmp_path):
    project(tmp_path)
    raw = tmp_path / ALLOWED_DIRS[2]
    raw.mkdir()
    (raw / "r.txt").write_text("unprocessed", encoding="utf-8")
    rel = f"{ALLOWED_DIRS[2]}/r.txt"
    with pytest.raises(ValueError, match="sensitive_tasks"):
        resolve_input(tmp_path, rel, cfg("cloud"))
    assert resolve_input(tmp_path, rel, cfg("local")).name == "r.txt"


def test_junction_into_raw_refused_in_cloud_mode(tmp_path):
    project(tmp_path)
    raw = tmp_path / ALLOWED_DIRS[2]
    raw.mkdir()
    (raw / "r.txt").write_text("unprocessed", encoding="utf-8")
    make_link(raw, tmp_path / "sources" / "via")
    with pytest.raises(ValueError, match="sensitive_tasks"):
        resolve_input(tmp_path, "sources/via/r.txt", cfg("cloud"))
    assert resolve_input(tmp_path, "sources/via/r.txt", cfg("local")).name == "r.txt"


def test_answer_is_masked(tmp_path):
    project(tmp_path)
    client = FakeClient(f"Contact {EMAIL}, PESEL {PESEL}.")
    out = run_local_task(tmp_path, "summarise", ["sources/a.md"], client=client)
    assert out["ok"] and out["error"] is None and out["model"] == "qwen3:8b"
    assert PESEL not in out["answer"] and EMAIL not in out["answer"]
    assert out["masked"] == 2
    assert len(client.calls) == 1 and "Customer note" in client.calls[0][1]


def test_remote_http_refused_nothing_sent(tmp_path):
    project(tmp_path, host="http://ollama.example.org:11434")
    client = FakeClient("x")
    out = run_local_task(tmp_path, "summarise", ["sources/a.md"], client=client)
    assert not out["ok"] and out["answer"] == "" and client.calls == []
    project(tmp_path, host="https://ollama.example.org")
    out = run_local_task(tmp_path, "summarise", ["sources/a.md"], client=FakeClient("fine"))
    assert out["ok"]


def test_missing_model_and_bad_input_send_nothing(tmp_path):
    project(tmp_path, local=None)
    client = FakeClient("x")
    assert not run_local_task(tmp_path, "t", ["sources/a.md"], client=client)["ok"]
    project(tmp_path)
    assert not run_local_task(tmp_path, "t", ["../x.md"], client=client)["ok"]
    assert client.calls == []


def test_ollama_error_has_no_answer(tmp_path):
    project(tmp_path)
    out = run_local_task(tmp_path, "t", ["sources/a.md"], client=FakeClient(error=OllamaError("down", "ollama serve")))
    assert not out["ok"] and "ollama serve" in out["error"] and out["answer"] == ""


def test_log_has_no_content(tmp_path):
    project(tmp_path)
    run_local_task(tmp_path, "summarise secretly", ["sources/a.md"], client=FakeClient(f"mail {EMAIL} PESEL {PESEL}"))
    log = (tmp_path / ".zavisha" / "local-llm.log").read_text(encoding="utf-8")
    row = json.loads(log.splitlines()[-1])
    assert row["model"] == "qwen3:8b" and row["paths"] == ["sources/a.md"] and row["masked"] == 2
    assert row["prompt_chars"] > 0 and row["answer_chars"] > 0 and "time" in row
    for text in (EMAIL, PESEL, "Customer note", "summarise secretly", "mail "):
        assert text not in log


def test_full_without_ner_fails_closed(tmp_path, monkeypatch):
    """No NER given: the default is the local GLiNER2 worker. Faked here as unavailable, it fails closed."""
    import subprocess
    from zavisha_core import ner as ner_mod

    project(tmp_path, level="full")
    runs = []

    def unavailable_run(cmd, **kwargs):
        runs.append((cmd, kwargs["env"]))
        return subprocess.CompletedProcess(cmd, 3, "", "model unavailable: OSError")

    monkeypatch.setattr(ner_mod, "run_bounded", unavailable_run)
    client = FakeClient("answer")
    out = run_local_task(tmp_path, "t", ["sources/a.md"], client=client)
    assert not out["ok"] and out["answer"] == "" and client.calls == []  # nothing was sent
    assert "unavailable" in out["error"] and "--allow-ner-download" in out["error"]
    assert runs and "--offline" in runs[0][0] and runs[0][1]["HF_HUB_OFFLINE"] == "1"  # never downloads
    # with a NER the answer is masked by it as well
    ner = lambda text: [("person", "Anna Nowak")]  # noqa: E731
    out = run_local_task(tmp_path, "t", ["sources/a.md"], client=FakeClient(f"Anna Nowak wrote {EMAIL}"), ner=ner)
    assert out["ok"] and "Anna Nowak" not in out["answer"] and EMAIL not in out["answer"] and out["masked"] == 2


def test_failing_ner_withholds_answer(tmp_path):
    project(tmp_path, level="full")

    def ner(text):
        raise RuntimeError("model crashed")

    out = run_local_task(tmp_path, "t", ["sources/a.md"], client=FakeClient(f"mail {EMAIL}"), ner=ner)
    assert not out["ok"] and out["answer"] == "" and EMAIL not in json.dumps(out)


def test_limits_on_paths_and_bytes(tmp_path):
    project(tmp_path)
    client = FakeClient("ok")
    out = run_local_task(tmp_path, "t", ["sources/a.md"] * (MAX_PATHS + 1), client=client)
    assert not out["ok"] and client.calls == []
    for i in range(6):
        (tmp_path / "sources" / f"f{i}.txt").write_bytes(b"a" * (MAX_INPUT_BYTES - 10))
    assert MAX_INPUT_BYTES * 6 > MAX_TOTAL_BYTES
    out = run_local_task(tmp_path, "t", [f"sources/f{i}.txt" for i in range(6)], client=client)
    assert not out["ok"] and "together" in out["error"] and client.calls == []
    (tmp_path / "sources" / "big.txt").write_bytes(b"a" * (MAX_INPUT_BYTES + 1))
    with pytest.raises(ValueError, match="larger"):
        read_input(tmp_path, "sources/big.txt", cfg())


def test_unverified_notes_have_no_offsets(tmp_path):
    project(tmp_path)
    wrong = PESEL[:-1] + str((int(PESEL[-1]) + 1) % 10)
    out = run_local_task(tmp_path, "t", ["sources/a.md"], client=FakeClient(f"number {wrong} here"))
    assert out["ok"] and out["unverified"]
    assert all("offset" not in n and wrong not in n for n in out["unverified"])


def test_full_default_ner_masks_answer(tmp_path, monkeypatch):
    """The default NER (fake run, no real worker) masks what the rules cannot know."""
    import subprocess
    from zavisha_core import ner as ner_mod

    project(tmp_path, level="full")

    def fake_run(cmd, **kwargs):
        text = json.loads(kwargs["input"])["text"]
        at = text.find("Zoe Example")
        spans = [{"start": at, "end": at + 11, "label": "person", "score": 0.9}] if at >= 0 else []
        return subprocess.CompletedProcess(cmd, 0, json.dumps({"spans": spans}), "")

    monkeypatch.setattr(ner_mod, "run_bounded", fake_run)
    out = run_local_task(tmp_path, "t", ["sources/a.md"], client=FakeClient("Zoe Example wrote"))
    assert out["ok"] and "Zoe" not in out["answer"] and "⟦person:" in out["answer"]


def test_ner_answer_respects_allow_lists_and_offsets(tmp_path):
    project(tmp_path, level="full")
    cfgfile = tmp_path / ".zavisha" / "config.yml"
    cfgfile.write_text(cfgfile.read_text(encoding="utf-8") +
                       "  dictionary:\n    allow_persons: [Anna Nowak]\n    allow_terms: [Example Corp]\n",
                       encoding="utf-8")
    ner = lambda text: [("person", "Anna Nowak"), ("org", "Example Corp"), ("person", "Zoe Example")]  # noqa: E731
    answer = "Anna Nowak, Example Corp and Zoe Example; Anna Nowak again"
    out = run_local_task(tmp_path, "t", ["sources/a.md"], client=FakeClient(answer), ner=ner)
    assert out["ok"] and out["answer"].startswith("Anna Nowak, Example Corp and ⟦person:")
    assert out["answer"].endswith("again") and out["answer"].count("Anna Nowak") == 2 and out["masked"] == 1


def test_full_level_has_no_probe_call_and_masks_task_first(tmp_path):
    """The first real NER call (the task that is sent) is the availability check; there is no 'Probe.' call."""
    project(tmp_path, level="full")
    seen = []

    def ner(text):
        seen.append(text)
        return []

    out = run_local_task(tmp_path, "list the open points", ["sources/a.md"], client=FakeClient("fine"), ner=ner)
    assert out["ok"]
    assert seen == ["list the open points", "fine"]


def test_full_level_unavailable_ner_sends_nothing(tmp_path):
    from zavisha_core.ner import NerUnavailable

    project(tmp_path, level="full")

    def ner(text):
        raise NerUnavailable("model is not downloaded", "ask the user")

    client = FakeClient("x")
    out = run_local_task(tmp_path, "t", ["sources/a.md"], client=client, ner=ner)
    assert not out["ok"] and client.calls == [] and "nothing was sent" in out["error"]
