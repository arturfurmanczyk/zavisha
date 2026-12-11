# Mock data

One JSON file per kind of record (`orders.json`, `products.json`), loaded in `index.html` with
`loadData("<file>.json")`. Everything here is invented; `proto.py check` scans `data/*.json` and fails when a value
looks like real personal data (the values are never printed, only counts per type).

- E-mail addresses only on `example.com`, `example.org` or a `*.test` domain (`anna@example.com`, `buyer@shop.test`).
- Identifiers such as PESEL, NIP, REGON, IBAN or card numbers only with an invalid checksum, so they cannot belong
  to anyone.
- No phone numbers; if a screen needs one, show a placeholder such as `+48 000 000 000` in the screen itself.
- No real names of people from the client's materials; use roles or obviously invented names.
- Never paste a client export here. If the user supplies real personal data, stop and offer `/privacy:anonymize`.
