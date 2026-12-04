# lr-clustering

Standalone clustering primitives and orchestration built around TF-IDF, PaCMAP,
HDBSCAN, and Optuna, plus the prompts and reply parser for the LLM description
of a cluster (`lr_clustering.description`: a 3–6 word label and a summary, as
JSON, in the language of the cluster's decisions).

## Layout

- `src/lr_clustering/`: package source code
- `tests/`: package-local test suite
- `pyproject.toml`: standalone package metadata

## Development

Install this package in editable mode from the library root when working on it
independently:

```bash
pip install -e .
pytest
```
