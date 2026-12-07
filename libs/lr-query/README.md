# lr-query

Standalone boolean-query parsing helpers. `lr_query.concepts` holds the
natural-language-to-boolean contract: the prompt asking a model for 2 to 4
concept groups with terms per language, the parser of its JSON reply and the
deterministic builder of the boolean query. `convert_nl_to_boolean` calls the
model through litellm (optional dependency); the options that depend on the
model (output cap, `temperature`, `reasoning_effort`) come from the caller as
`request_options`.

## Layout

- `src/lr_query/`: package source code
- `tests/`: package-local test suite
- `pyproject.toml`: standalone package metadata

## Development

Install this package in editable mode from the library root when working on it
independently:

```bash
pip install -e .
pytest
```
