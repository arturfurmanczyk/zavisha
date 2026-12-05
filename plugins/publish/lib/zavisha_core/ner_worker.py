"""GLiNER2 worker, run by `SubprocessNer` through `uv run --with gliner2[local]`: stdin JSON in, stdout JSON out.

Input:  {"text", "model_id", "labels", "threshold"}.  Output: {"spans": [{"start", "end", "label", "score"}]},
offsets into the whole input text. The text is never written anywhere else and never printed. The functions
below `main` do not need gliner2, so chunking and merging are testable with a fake model.
Exit codes: 0 ok, 3 model could not be loaded, 4 gliner2/torch could not be imported, 1 anything else.
"""
from __future__ import annotations

import contextlib
import json
import re
import sys

MAX_WORDS = 384  # chunk size in whitespace words (model card advice for long documents)
OVERLAP_WORDS = 64
_WORD = re.compile(r"\S+")
_PARAGRAPH_GAP = re.compile(r"\n[^\S\n]*\n")


def split_chunks(text: str, max_words: int = MAX_WORDS, overlap: int = OVERLAP_WORDS) -> list[tuple[int, int]]:
    """Character ranges `(start, end)` of chunks of at most `max_words` whitespace words, consecutive chunks
    sharing `overlap` words. A chunk ends at a paragraph boundary when one lies in its second half."""
    if max_words < 1 or not 0 <= overlap < max_words:
        raise ValueError("need max_words >= 1 and 0 <= overlap < max_words")
    words = [m.span() for m in _WORD.finditer(text)]
    n = len(words)
    if n == 0:
        return []
    breaks = [i > 0 and bool(_PARAGRAPH_GAP.search(text, words[i - 1][1], words[i][0])) for i in range(n)]
    chunks, start = [], 0
    while True:
        end = min(start + max_words, n)
        if end < n:
            low = start + max(overlap + 1, max_words // 2)
            cut = next((i for i in range(end, low - 1, -1) if breaks[i]), None)
            if cut:
                end = cut
        chunks.append((words[start][0], words[end - 1][1]))
        if end >= n:
            return chunks
        start = end - overlap if end - overlap > start else end


def _entities(result, chunk: str, base: int, threshold: float):
    """(start, end, label, score) with offsets into the whole text, from a GLiNER2 `extract_entities` result."""
    entities = result.get("entities", result) if isinstance(result, dict) else {}
    for label, items in entities.items():
        for item in items or []:
            if isinstance(item, str):
                item = {"text": item}
            score = float(item.get("confidence", item.get("score", 1.0)))
            if score < threshold:
                continue
            if "start" in item and "end" in item:
                starts = [(int(item["start"]), int(item["end"]))]
            else:  # no offsets in the result: every occurrence of the surface form in the chunk
                surface = item.get("text", "")
                starts = [(m.start(), m.end()) for m in re.finditer(re.escape(surface), chunk)] if surface else []
            for a, b in starts:
                if 0 <= a < b <= len(chunk):
                    yield base + a, base + b, label, score


def merge_spans(spans: list[tuple[int, int, str, float]]) -> list[tuple[int, int, str, float]]:
    """Union of overlapping spans of one label (best score kept); where spans of different labels overlap the
    better-scored one keeps the overlap and the other keeps only its uncovered parts."""
    merged: list[list] = []
    for a, b, label, score in sorted(spans, key=lambda s: (s[2], s[0], s[1])):
        last = merged[-1] if merged else None
        if last and last[2] == label and a < last[1]:
            last[1], last[3] = max(last[1], b), max(last[3], score)
        else:
            merged.append([a, b, label, score])
    kept: list[list] = []
    for a, b, label, score in sorted(merged, key=lambda s: (-s[3], -(s[1] - s[0]), s[0])):
        # the lower-scored span keeps the parts the better spans do not cover: nothing is left in clear text
        cursor = a
        for k in sorted(kept, key=lambda k: k[0]):
            if k[1] <= cursor or k[0] >= b:
                continue
            if k[0] > cursor:
                kept.append([cursor, k[0], label, score])
            cursor = max(cursor, k[1])
        if cursor < b:
            kept.append([cursor, b, label, score])
    return [tuple(s) for s in sorted(kept)]


def extract_spans(model, text: str, labels: list[str], threshold: float, max_words: int = MAX_WORDS,
                  overlap: int = OVERLAP_WORDS) -> list[tuple[int, int, str, float]]:
    found = []
    for start, end in split_chunks(text, max_words, overlap):
        chunk = text[start:end]
        result = model.extract_entities(chunk, labels, threshold=threshold, include_confidence=True,
                                        include_spans=True)
        found.extend(_entities(result, chunk, start, threshold))
    return merge_spans(found)


def main() -> int:
    try:
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        text, model_id = payload["text"], payload["model_id"]
        labels, threshold = list(payload["labels"]), float(payload["threshold"])
    except (ValueError, KeyError, TypeError):
        sys.stderr.write("bad worker input\n")
        return 1
    # Libraries may print progress to stdout: stdout carries only the JSON, anything else goes to stderr.
    try:
        with contextlib.redirect_stdout(sys.stderr):
            from gliner2 import GLiNER2
    except Exception as exc:  # ImportError, or an OS error while loading a native library
        sys.stderr.write(f"gliner2 not importable: {type(exc).__name__}: {exc}\n")
        return 4
    try:
        with contextlib.redirect_stdout(sys.stderr):
            model = GLiNER2.from_pretrained(model_id)
    except Exception as exc:  # no network and no cached model, or a library that cannot load
        sys.stderr.write(f"model unavailable: {type(exc).__name__}: {exc}\n")
        return 3
    try:
        with contextlib.redirect_stdout(sys.stderr):
            spans = extract_spans(model, text, labels, threshold)
    except Exception as exc:  # the message may quote the text: print the type only
        sys.stderr.write(f"extraction failed: {type(exc).__name__}\n")
        return 1
    out = {"spans": [{"start": a, "end": b, "label": label, "score": score} for a, b, label, score in spans]}
    sys.stdout.buffer.write(json.dumps(out).encode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
