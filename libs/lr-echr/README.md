# lr-echr

Framework-free client and mapper for European Court of Human Rights case law
published on [HUDOC](https://hudoc.echr.coe.int). It reads judgments, decisions
and Commission reports (including those of the former European Commission of
Human Rights) and turns them into documents for the app's `echr` case-law index.

- `lr_echr.query`: HUDOC query builder (`HudocQuery`, with respondent,
  collection, importance, language, date and article filters; `build_query`,
  `build_itemid_query`)
- `lr_echr.scope`: `leading_scope`, the searches of the leading scope (every
  case against Switzerland, then the Court's leading case law against every
  State)
- `lr_echr.client`: `HudocClient` (throttled requests, retries with backoff, a
  circuit breaker when HUDOC keeps refusing, paging, id lists, full-text
  download with the OCR layer of scans)
- `lr_echr.records`: `HudocRecord`, the typed view of a HUDOC metadata row
- `lr_echr.text`: HUDOC HTML and scan PDFs to plain text (`html_to_text`,
  `pdf_to_text`), language detection and truncation checks
- `lr_echr.citation`: case names, dates, Convention articles, official report
  references and citations in French, English, German and Italian
- `lr_echr.mapping`: `map_record`, the Elasticsearch document
- `lr_echr.twins`: `resolve_twins`, one document per text when HUDOC files a
  bilingual scan under both languages

```python
from lr_echr import HudocClient, HudocQuery, map_record

client = HudocClient()
for record in client.iter_records(HudocQuery(articles=("5",)), limit=5):
    content = client.fetch_text(record.itemid)
    document = map_record(record, content.text, ocr=content.ocr)
```

ECHR documents may be reproduced for private use and for information and
education purposes with the credit « © ECHR-CEDH »; commercial use needs the
Court's prior written permission. German and Italian documents are third-party
translations or summaries and are credited to their authors. See
`docs/echr-integration.md`.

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
