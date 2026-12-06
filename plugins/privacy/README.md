# privacy

Anonymization of sources and outputs (levels off/rules/full) with local PII detection.

Version 0.5.0. `/privacy:anonymize` turns a text file from the raw folder into anonymised Markdown in `sources/`, with stable pseudonyms such as `⟦phone:abcd⟧` (the pseudonym map is kept outside the repository). The plugin also carries the raw sources guard hook, the same as the analyst plugin.

## Levels

| Level | What it does |
| --- | --- |
| `off` | No masking. |
| `rules` | Regex rules for well-formed identifiers (PESEL, NIP, IBAN, e-mail, phone, listed names). |
| `full` | The rules plus local named-entity recognition (GLiNER2) for names, organisations and addresses. |

A call can ask for a level but never one weaker than the project's `privacy.level`.

## Level full

- Model: GLiNER2 `fastino/gliner2-privacy-filter-PII-multi`, about 1228 MB, plus `torch` and its dependencies (several hundred MB or more). It runs only on this computer, in an isolated worker started with `uv run`.
- It is offline by default. A missing model or package makes the level `full` fail with the reason (the file is quarantined, nothing is written); there is no silent fallback to rules.
- Download needs your consent, once, after you have seen the model name and size, and it is the separate flag `--allow-ner-download`. The flag `--allow-download` belongs to the Whisper model for recordings (analyst `media_import.py`) and never downloads GLiNER2.
- Quality on Polish text is unverified (the model card lists en, fr, es, de, it, pt, nl), as is recall for organisations. The regex rules always win on overlap.
