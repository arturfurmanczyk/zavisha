"""SubprocessNer with a fake `run`, and the worker's chunking and merging with a fake model.

The real worker (`uv run --with gliner2`) never runs here; the real-model test is opt-in (ZAVISHA_TEST_GLINER)."""
import json
import os
import subprocess

import pytest

from zavisha_core import ner as ner_mod
from zavisha_core import ner_worker
from zavisha_core.ner import (DEFAULT_MODEL_ID, GLINER2_MODEL_SIZE_MB, GLINER2_VERSION, NER_LABELS, NerUnavailable,
                              Span, SubprocessNer)

TEXT = "Anna Nowak works at Example Corp in Warsaw."


class FakeRun:
    def __init__(self, stdout="", stderr="", code=0, exc=None):
        self.stdout, self.stderr, self.code, self.exc, self.calls = stdout, stderr, code, exc, []

    def __call__(self, cmd, **kwargs):
        self.calls.append((cmd, kwargs))
        if self.exc:
            raise self.exc
        return subprocess.CompletedProcess(cmd, self.code, self.stdout, self.stderr)


def test_worker_json_to_spans():
    out = json.dumps({"spans": [{"start": 0, "end": 10, "label": "person", "score": 0.9},
                                {"start": 20, "end": 32, "label": "organization", "score": 0.7},
                                {"start": 0, "end": 5, "label": "email", "score": 0.9},  # not a NER label
                                {"start": 5, "end": 999, "label": "address", "score": 0.9}]})  # out of range
    run = FakeRun(stdout=out)
    spans = SubprocessNer(run=run)(TEXT)
    assert spans == [Span(0, 10, "person", 0.9), Span(20, 32, "org", 0.7)]
    cmd, kwargs = run.calls[0]
    assert cmd[:2] == ["uv", "run"] and "--no-project" in cmd and f"gliner2[local]=={GLINER2_VERSION}" in cmd
    assert cmd[-1].endswith("ner_worker.py") and "--offline" in cmd
    payload = json.loads(kwargs["input"])  # the text goes through stdin only
    assert payload["text"] == TEXT and payload["model_id"] == DEFAULT_MODEL_ID and TEXT not in " ".join(cmd)
    assert payload["labels"] == list(NER_LABELS) and payload["threshold"] == 0.5


def test_garbage_output_is_unavailable():
    with pytest.raises(NerUnavailable):
        SubprocessNer(run=FakeRun(stdout="not json"))(TEXT)


def test_missing_package_unavailable():
    run = FakeRun(code=4, stderr="gliner2 not importable: ModuleNotFoundError")
    with pytest.raises(NerUnavailable) as exc:
        SubprocessNer(run=run)(TEXT)
    assert "--allow-ner-download" in exc.value.hint and exc.value.size_mb == GLINER2_MODEL_SIZE_MB
    assert str(GLINER2_MODEL_SIZE_MB) in exc.value.hint and "torch" in exc.value.hint
    uv_offline = FakeRun(code=2, stderr="error: No solution found when resolving: gliner2[local]==2.2.0 (offline)")
    with pytest.raises(NerUnavailable) as exc:
        SubprocessNer(run=uv_offline)(TEXT)
    assert "--allow-ner-download" in exc.value.hint


def test_missing_model_offline_unavailable():
    run = FakeRun(code=3, stderr="model unavailable: OSError: not in cache")
    with pytest.raises(NerUnavailable) as exc:
        SubprocessNer(run=run)(TEXT)
    env = run.calls[0][1]["env"]
    assert env["HF_HUB_OFFLINE"] == "1" and "--offline" in run.calls[0][0]
    assert DEFAULT_MODEL_ID in exc.value.reason and "--allow-ner-download" in exc.value.hint
    assert "unverified" in exc.value.hint  # Polish quality and org recall are said honestly


def test_allow_download_is_online(monkeypatch):
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    run = FakeRun(stdout=json.dumps({"spans": []}))
    assert SubprocessNer(allow_download=True, run=run)(TEXT) == []
    cmd, kwargs = run.calls[0]
    assert "--offline" not in cmd and "HF_HUB_OFFLINE" not in kwargs["env"]


def test_dll_blocked_unavailable():
    run = FakeRun(code=4, stderr="ImportError: DLL load failed while importing _C: blocked by Application Control")
    with pytest.raises(NerUnavailable) as exc:
        SubprocessNer(run=run)(TEXT)
    hint = exc.value.hint
    assert "user's decision" in hint and "WSL" in hint and "--allow-ner-download" not in hint


def test_timeout_unavailable():
    run = FakeRun(exc=subprocess.TimeoutExpired(["uv"], 5))
    with pytest.raises(NerUnavailable) as exc:
        SubprocessNer(run=run, timeout=5)(TEXT)
    assert "5 s" in exc.value.reason


def test_uv_missing_unavailable():
    with pytest.raises(NerUnavailable) as exc:
        SubprocessNer(run=FakeRun(exc=FileNotFoundError("uv")))(TEXT)
    assert "uv" in exc.value.reason


def test_unknown_failure_unavailable():
    with pytest.raises(NerUnavailable) as exc:
        SubprocessNer(run=FakeRun(code=1, stderr="extraction failed: ValueError"))(TEXT)
    assert "exit code 1" in exc.value.reason


# --- worker: chunking and merging, no gliner2 -----------------------------------------------------

def words(n, prefix="w"):
    return " ".join(f"{prefix}{i}" for i in range(n))


def test_chunks_short_text_single():
    text = "  Hello there.  "
    assert ner_worker.split_chunks(text) == [(2, 14)]
    assert ner_worker.split_chunks("   ") == []


def test_chunks_limits_and_overlap():
    text = words(1000)
    chunks = ner_worker.split_chunks(text, 384, 64)
    counts = [len(text[a:b].split()) for a, b in chunks]
    assert all(c <= 384 for c in counts) and len(chunks) >= 3
    assert chunks[0][0] == 0 and chunks[-1][1] == len(text)
    for (a1, b1), (a2, b2) in zip(chunks, chunks[1:]):
        shared = len(text[a2:b1].split())
        assert shared == 64 and a2 > a1  # exact overlap, progress
    covered = set()
    for a, b in chunks:
        covered |= set(text[a:b].split())
    assert covered == set(text.split())


def test_chunks_prefer_paragraph_boundary():
    text = words(300) + "\n\n" + words(300, "p")
    chunks = ner_worker.split_chunks(text, 384, 64)
    first = text[chunks[0][0]:chunks[0][1]]
    assert first.endswith("w299") and "p0" not in first  # cut at the paragraph break
    assert text[chunks[1][0]:chunks[1][1]].split()[0] == "w236"  # then 64 words of overlap
    with pytest.raises(ValueError):
        ner_worker.split_chunks("a b", 10, 10)


class FakeModel:
    """Finds fixed surface forms; returns offsets relative to the chunk like the real API."""

    def __init__(self, surfaces):
        self.surfaces, self.chunks = surfaces, []

    def extract_entities(self, text, labels, threshold, include_confidence, include_spans):
        self.chunks.append(text)
        out = {}
        for surface, label, score in self.surfaces:
            at = text.find(surface)
            while at != -1:
                out.setdefault(label, []).append({"text": surface, "confidence": score, "start": at,
                                                  "end": at + len(surface)})
                at = text.find(surface, at + 1)
        return {"entities": out}


def test_extract_offsets_refer_to_whole_text_and_merge_overlap():
    text = words(500) + " Anna Nowak " + words(100, "x") + " Example Corp " + words(500, "y")
    model = FakeModel([("Anna Nowak", "person", 0.9), ("Example Corp", "organization", 0.4),
                       ("Example Corp", "organization", 0.8)])
    spans = ner_worker.extract_spans(model, text, list(NER_LABELS), 0.5, 384, 64)
    assert len(model.chunks) >= 3
    found = [(text[a:b], label) for a, b, label, _ in spans]
    assert found == [("Anna Nowak", "person"), ("Example Corp", "organization")]  # one span each despite overlap
    assert all(score >= 0.5 for *_, score in spans)


def test_merge_spans_keeps_uncovered_parts_of_the_loser():
    merged = ner_worker.merge_spans([(0, 10, "person", 0.6), (5, 15, "person", 0.9), (12, 20, "address", 0.5),
                                     (30, 40, "organization", 0.8), (32, 36, "person", 0.7)])
    # the lower-scored span keeps what the better one does not cover: every character stays covered
    assert merged == [(0, 15, "person", 0.9), (15, 20, "address", 0.5), (30, 40, "organization", 0.8)]
    covered = {i for a, b, *_ in merged for i in range(a, b)}
    assert covered == set(range(0, 20)) | set(range(30, 40))


def test_merge_spans_probe_person_and_address():
    text = "Jan Kowalski ul. Kowalskiego 5 Warszawa"
    merged = ner_worker.merge_spans([(0, 12, "person", 0.9), (4, len(text), "address", 0.6)])
    assert merged == [(0, 12, "person", 0.9), (12, len(text), "address", 0.6)]
    assert {i for a, b, *_ in merged for i in range(a, b)} == set(range(len(text)))  # nothing left in clear


def test_merge_spans_winner_inside_loser_splits_it():
    merged = ner_worker.merge_spans([(0, 30, "address", 0.5), (10, 15, "person", 0.9)])
    assert merged == [(0, 10, "address", 0.5), (10, 15, "person", 0.9), (15, 30, "address", 0.5)]


def test_chunking_crlf_unicode_and_boundary_name():
    text = words(383, "ż") + "\r\n Żaneta Źdźbło\r\n\r\n" + words(500, "ą") + " 😀Żaneta Źdźbło"
    model = FakeModel([("Żaneta Źdźbło", "person", 0.9), ("Żaneta", "person", 0.7)])
    spans = ner_worker.extract_spans(model, text, ["person"], 0.5)
    assert [text[a:b] for a, b, *_ in spans] == ["Żaneta Źdźbło", "Żaneta Źdźbło"]
    chunks = ner_worker.split_chunks(text)
    for (a1, b1), (a2, b2) in zip(chunks, chunks[1:]):
        assert len(text[a1:b1].split()) <= 384 and a2 > a1


def test_worker_main_keeps_stdout_for_json(monkeypatch):
    """Anything a library prints while loading goes to stderr; stdout carries only the JSON."""
    import io
    import sys
    import types

    class FakeGliner:
        @classmethod
        def from_pretrained(cls, model_id):
            print("Downloading model files ...")  # library noise on stdout
            return cls()

        def extract_entities(self, text, labels, **kwargs):
            print("progress")
            return {"entities": {"person": [{"text": "Anna", "confidence": 0.9, "start": 0, "end": 4}]}}

    module = types.ModuleType("gliner2")
    module.GLiNER2 = FakeGliner
    monkeypatch.setitem(sys.modules, "gliner2", module)
    payload = json.dumps({"text": "Anna here", "model_id": "m", "labels": ["person"], "threshold": 0.5})
    stdin = io.TextIOWrapper(io.BytesIO(payload.encode("utf-8")), encoding="utf-8")
    stdout_bytes, stderr = io.BytesIO(), io.StringIO()
    stdout = io.TextIOWrapper(stdout_bytes, encoding="utf-8")
    monkeypatch.setattr(sys, "stdin", stdin)
    monkeypatch.setattr(sys, "stdout", stdout)
    monkeypatch.setattr(sys, "stderr", stderr)
    assert ner_worker.main() == 0
    stdout.flush()
    assert json.loads(stdout_bytes.getvalue().decode("utf-8")) == {
        "spans": [{"start": 0, "end": 4, "label": "person", "score": 0.9}]}
    assert "Downloading" in stderr.getvalue()


def test_uv_missing_hint_does_not_suggest_download():
    with pytest.raises(NerUnavailable) as exc:
        SubprocessNer(run=FakeRun(exc=FileNotFoundError("uv")))(TEXT)
    assert "Install uv" in exc.value.hint and "--allow-ner-download" not in exc.value.hint


def test_hints_without_download_flag_where_download_does_not_help():
    for kwargs in ({"exc": subprocess.TimeoutExpired(["uv"], 5)}, {"code": 1, "stderr": "extraction failed"},
                   {"code": 4, "stderr": "DLL load failed"}):
        with pytest.raises(NerUnavailable) as exc:
            SubprocessNer(run=FakeRun(**kwargs))(TEXT)
        assert "--allow-ner-download" not in exc.value.hint and exc.value.size_mb == GLINER2_MODEL_SIZE_MB


def test_download_run_gets_a_longer_timeout():
    run = FakeRun(stdout=json.dumps({"spans": []}))
    SubprocessNer(allow_download=True, run=run)(TEXT)
    SubprocessNer(run=run)(TEXT)
    assert run.calls[0][1]["timeout"] == 3600 and run.calls[1][1]["timeout"] == 600


def test_result_without_offsets_uses_surface_form():
    class NoOffsets:
        def extract_entities(self, text, labels, **kwargs):
            return {"entities": {"person": ["Anna Nowak", {"text": "Jan", "confidence": 0.2}]}}

    spans = ner_worker.extract_spans(NoOffsets(), "Anna Nowak and Anna Nowak", ["person"], 0.5)
    assert [(a, b) for a, b, *_ in spans] == [(0, 10), (15, 25)]


@pytest.mark.skipif(not os.environ.get("ZAVISHA_TEST_GLINER"), reason="needs the downloaded model; opt-in")
def test_real_model(monkeypatch):  # pragma: no cover - never runs by default
    from zavisha_core import ner

    monkeypatch.undo()  # drop the guard: this test is the user's own, explicit run
    spans = ner.SubprocessNer(DEFAULT_MODEL_ID)(TEXT)
    assert any(s.label == "person" for s in spans)
