# lr-echr

Framework-free client and mapper for European Court of Human Rights case law
published on [HUDOC](https://hudoc.echr.coe.int). It reads judgments and
decisions (including those of the former European Commission of Human Rights)
and turns them into documents for the app's `echr` case-law index.

- `lr_echr.query`: HUDOC query builder (`HudocQuery`, `build_query`)
- `lr_echr.client`: `HudocClient` (throttled requests, retries with backoff,
  paging, full-text download)
- `lr_echr.records`: `HudocRecord`, the typed view of a HUDOC metadata row
- `lr_echr.text`: HUDOC HTML to plain text (`html_to_text`)
- `lr_echr.citation`: case names, dates, Convention articles and citations in
  French and English
- `lr_echr.mapping`: `map_record`, the Elasticsearch document

```python
from lr_echr import HudocClient, HudocQuery, map_record

client = HudocClient()
for record in client.iter_records(HudocQuery(articles=("5",)), limit=5):
    document = map_record(record, client.fetch_text(record.itemid))
```

ECHR documents may be reproduced for private use and for information and
education purposes with the credit « © ECHR-CEDH »; commercial use needs the
Court's prior written permission. See `docs/echr-integration.md`.

## Layout

- `src/lr_echr/`: package source code
- `tests/`: package-local test suite with trimmed fixtures recorded from HUDOC
- `pyproject.toml`: standalone package metadata

## Development

Install this package in editable mode from the library root when working on it
independently:

```bash
pip install -e .
pytest
```
