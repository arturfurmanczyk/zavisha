"""Local named-entity recognition for privacy level `full`: GLiNER2 in a subprocess.

The model runs only on this machine. `uv run --no-project --with "gliner2[local]==<version>"` starts
`ner_worker.py`, the text goes in through stdin and the spans come back as JSON on stdout. Without
`allow_download` the call is offline (`uv --offline`, `HF_HUB_OFFLINE=1`): a missing package or model means
`NerUnavailable`, never a silent download and never a silent fallback to rules. The user agrees to a
download once, after being told the model name and size (the skills pass `--allow-ner-download` only then).

Quality notes that the messages repeat on purpose: the model card lists en, fr, es, de, it, pt, nl, not Polish,
so quality on Polish text is unverified, and recall for organisations is unverified too. Regex rules stay in
force and always win on overlap.
"""
from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .spec_engine import run_bounded

GLINER2_VERSION = "2.2.0"
GLINER2_MODEL_SIZE_MB = 1228  # model.safetensors, decimal MB; torch and its dependencies come on top
DEFAULT_MODEL_ID = "fastino/gliner2-privacy-filter-PII-multi"
THRESHOLD = 0.5
# model label -> pseudonym type. The card lists 42 labels incl. person and address; `organization` was not
# confirmed on the card, so org recall is unverified.
NER_LABELS = {"person": "person", "organization": "org", "address": "address"}
DOWNLOAD_TIMEOUT = 3600  # a first run downloads the model and torch
WORKER = Path(__file__).with_name("ner_worker.py")

POLISH_NOTE = ("quality on Polish text is unverified (the model card lists en, fr, es, de, it, pt, nl) and "
               "organisation recall is unverified; regex rules stay in force and win on overlap")

# Worker exit codes (ner_worker.py): 3 model could not be loaded, 4 gliner2 or torch could not be imported.
EXIT_MODEL, EXIT_PACKAGE = 3, 4


@dataclass
class Span:
    start: int
    end: int
    label: str  # pseudonym type (person, org, address)
    score: float


class NerUnavailable(Exception):
    """NER cannot run. `reason` says why, `hint` what the user can do, `size_mb` the model download size."""

    def __init__(self, reason: str, hint: str = "", size_mb: int = GLINER2_MODEL_SIZE_MB):
        super().__init__(reason)
        self.reason, self.hint, self.size_mb = reason, hint, size_mb

    def message(self) -> str:
        return f"{self.reason}. {self.hint}" if self.hint else self.reason


def download_hint(model_id: str = DEFAULT_MODEL_ID) -> str:
    return (f"With the user's consent after they have seen the model name and size, rerun with --allow-ner-download: "
            f"it downloads GLiNER2 model '{model_id}' (about {GLINER2_MODEL_SIZE_MB} MB) and the package "
            f"gliner2[local]=={GLINER2_VERSION} with torch and its dependencies on top (several hundred MB or "
            f"more). Note: {POLISH_NOTE}")


APP_CONTROL_HINT = ("Windows Application Control (or a missing system library) blocked a native library that the "
                    "model needs. Whether to allow it is the user's decision: allow the library, or run the "
                    "import in WSL/Linux. Nothing was worked around")

_DLL_MARKERS = ("dll load failed", "application control", "blocked by your organization",
                "blocked this file", "winerror 4551", "winerror 1260")


class SubprocessNer:
    """Callable `text -> list[Span]` that runs the GLiNER2 worker in a bounded subprocess."""

    def __init__(self, model_id: str = DEFAULT_MODEL_ID, allow_download: bool = False,
                 run: Callable | None = None, timeout: float | None = None):
        self.model_id, self.allow_download = model_id, allow_download
        self.timeout = timeout if timeout is not None else (DOWNLOAD_TIMEOUT if allow_download else 600)
        self._run = run

    def command(self) -> list[str]:
        cmd = ["uv", "run"]
        if not self.allow_download:
            cmd.append("--offline")
        cmd += ["--no-project", "--with", f"gliner2[local]=={GLINER2_VERSION}", "python", str(WORKER)]
        return cmd

    def environment(self) -> dict[str, str]:
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "utf-8"
        if self.allow_download:
            env.pop("HF_HUB_OFFLINE", None)
        else:
            env["HF_HUB_OFFLINE"] = "1"
        return env

    def __call__(self, text: str) -> list[Span]:
        run = self._run or run_bounded  # looked up late so tests can replace it
        payload = json.dumps({"text": text, "model_id": self.model_id, "labels": list(NER_LABELS),
                              "threshold": THRESHOLD}, ensure_ascii=False)
        try:
            proc = run(self.command(), timeout=self.timeout, env=self.environment(), input=payload)
        except subprocess.TimeoutExpired:
            raise NerUnavailable(f"the NER worker did not finish within {int(self.timeout)} s",
                                 "Retry; the first run of a large model can be slow. Nothing was written") from None
        except OSError as exc:
            raise NerUnavailable(f"the NER worker could not be started ({type(exc).__name__}); is uv installed?",
                                 "Install uv (the user does it), then retry") from None
        stderr = (proc.stderr or "").lower()
        if any(marker in stderr for marker in _DLL_MARKERS):
            raise NerUnavailable("a native library of the NER model could not be loaded", APP_CONTROL_HINT)
        if proc.returncode == EXIT_MODEL or "model unavailable" in stderr:
            where = "is not downloaded" if not self.allow_download else "could not be loaded"
            raise NerUnavailable(f"GLiNER2 model '{self.model_id}' {where}", download_hint(self.model_id))
        if proc.returncode != 0:
            package = proc.returncode == EXIT_PACKAGE or "gliner2" in stderr or "no solution found" in stderr
            reason = (f"the package gliner2[local]=={GLINER2_VERSION} is not available "
                      f"{'offline' if not self.allow_download else 'or could not be installed'}"
                      if package else f"the NER worker failed (exit code {proc.returncode})")
            raise NerUnavailable(reason, download_hint(self.model_id) if package else
                                 "Retry; if it keeps failing, the user can set privacy.level to rules")
        return _parse(proc.stdout, len(text))


def _parse(stdout: str, length: int) -> list[Span]:
    try:
        raw = json.loads(stdout or "")["spans"]
        spans = []
        for item in raw:
            label = NER_LABELS.get(item["label"], item["label"] if item["label"] in NER_LABELS.values() else None)
            start, end = int(item["start"]), int(item["end"])
            if label and 0 <= start < end <= length:
                spans.append(Span(start, end, label, float(item.get("score", 0.0))))
    except (ValueError, KeyError, TypeError, AttributeError):
        raise NerUnavailable("the NER worker returned output that could not be read",
                             "Retry; if it keeps failing, the user can set privacy.level to rules") from None
    return spans
