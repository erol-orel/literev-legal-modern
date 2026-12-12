# lr-commentary

Framework-free client, parser and index of the open-access commentaries on Swiss
federal law published by [Onlinekommentar.ch](https://onlinekommentar.ch) (legal
doctrine), article by article. It reads the platform's public JSON API and turns
each commentary into one Elasticsearch document per margin paragraph (« N. 12
»), which the statute API shows and the legal research engine quotes and cites.

- `lr_commentary.client`: `OnlineKommentarClient` (sequential requests at least
  1.5 s apart, retries with backoff, `Retry-After`, a generic User-Agent naming
  the application); list pages, details, the original language from the
  commentary page
- `lr_commentary.titles`: `parse_title`, what a title comments (articles, part
  of an article, preliminary remarks, introduction, act abbreviation)
- `lr_commentary.content`: `parse_content`, the HTML split into margin
  paragraphs (footnotes and bibliography left out, headings kept)
- `lr_commentary.works`: the four language versions of one commentary (`Work`)
  and its original language (the only version with footnotes)
- `lr_commentary.acts`: `resolve_sr`, the SR number the official abbreviations
  name in the `lr_fedlex` catalogue
- `lr_commentary.mapping` / `lr_commentary.index`: the documents, the index
  mapping and the bulk actions
- `lr_commentary.importer`: `import_commentaries`, every work's documents
  (versions already indexed with the same date reused)
- `lr_commentary.store`: `ElasticsearchCommentaryStore`, the research engine's
  `DoctrinePort` (`passages`), the commentaries on an article (`commentaries`)
  and the coverage counts (`coverage`)

```python
from lr_commentary import OnlineKommentarClient, import_commentaries

client = OnlineKommentarClient()
for documents in import_commentaries(client, limit=2):
    print(documents[0]["citation"], len(documents))
```

## Licence and attribution

The commentaries are published under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) (« Der Onlinekommentar
benutzt die Lizenz CC-BY »,
https://onlinekommentar.ch/de/creative-commons-license); the copyright stays
with the authors. Wherever a commentary's text is shown, name its authors, the
commentary (suggested citation), Onlinekommentar.ch with a link to the
paragraph, and the licence with its link; say that the text is an extract
(footnotes left out) and, for a version in another language than the original,
that it is the platform's machine translation. Every indexed document carries
these fields. See `docs/doctrine.md`.

## Layout

- `src/lr_commentary/`: package source code
- `tests/`: package-local test suite with trimmed responses recorded from
  onlinekommentar.ch (licence in `tests/conftest.py`)
- `pyproject.toml`: standalone package metadata

## Development

Install this package in editable mode from the library root when working on it
independently:

```bash
pip install -e .
pytest
```
