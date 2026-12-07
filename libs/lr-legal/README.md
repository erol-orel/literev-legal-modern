# lr-legal

Standalone helpers for French legal sentence splitting and major/minor
extraction workflows, legal references, case citations, and `split_decision`,
which finds the facts, the reasoning and the operative part of a Swiss or ECtHR
decision (French, German, Italian, English).

## Layout

- `src/lr_legal/`: package source code
- `tests/`: package-local test suite
- `pyproject.toml`: standalone package metadata

## Development

Install this package in editable mode from the library root when working on it
independently:

```bash
pip install -e .
pytest
```
