# lr-fedlex

Swiss federal legislation from [Fedlex](https://www.fedlex.admin.ch) as an
article-level statute index: the act catalogue, the Fedlex SPARQL/filestore
client, the Akoma Ntoso parser, the citation parser
(`art. 429 al. 1 let. c CPP`, `Art. 429 Abs. 1 lit. c StPO`, ...) and the
`fedlex_articles` Elasticsearch documents and `StatutePort` store. Geneva
cantonal law too: the rsGE catalogue (`geneva`), the silgeneve.ch client and
HTML parser (`silgeneve`), the Geneva citations (`art. 62 LPA/GE`, or
`art. 62 LPA` with `canton="GE"`) and the `rsge_articles` store. No Django
imports. See [docs/statutes.md](../../docs/statutes.md).

```python
from lr_fedlex import ElasticsearchStatuteStore, parse_reference

ref = parse_reference("art. 429 al. 1 let. c CPP")
# StatuteReference(act="CPP", sr="312.0", article="429", paragraph="1", letter="c", ...)
store = ElasticsearchStatuteStore(es_client)
article = store.get(ref.act, ref.article, lang="de")  # the StPO text
```

## Layout

- `src/lr_fedlex/`: package source code
- `tests/`: package-local tests; `tests/fixtures/` holds trimmed real Fedlex
  files (CPP Title 10 in fr and de, ECHR art. 5-6 in fr, samples of the CP, CC
  and Constitution), a real SPARQL answer and trimmed silgeneve.ch act pages
  (`silgeneve_*_html.txt`)
- `pyproject.toml`: standalone package metadata

## Development

Run the suite from the repository root with the app's pytest configuration:

```bash
makim tests.lib --lib lr-fedlex
```
