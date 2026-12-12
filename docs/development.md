# Development

```bash
uv sync                              # install everything
uv run pytest                        # tests, offline (~10 s)
uv run pytest --record-mode=once     # record cassettes for new network tests
uv run ruff format . && uv run ruff check . --fix
uv run mypy                          # strict type checking of src/
uv run mkdocs serve                  # this documentation, live
```

## Tests and data

- Network calls are recorded with `pytest-recording` (VCR cassettes in `tests/cassettes/`).
- Reports come from `tests/fixtures/filings/`: real filings trimmed to the mapped concepts,
  regenerated with `uv run python scripts/make_fixtures.py`. Full filings are never committed.
- Every new concept mapping needs a test against a real filing.

## Demo GIF

The GIF in the README is rendered from the real CLI output; regenerate it when the output changes:

```powershell
uv run python scripts/make_demo_gif.py
```

## Conventions

- Conventional commits (`feat:`, `fix:`, `docs:`, `test:`, `chore:`), one branch per feature.
- `CHANGELOG.md` follows Keep a Changelog.
- CI (GitHub Actions) runs ruff, mypy, the tests on Python 3.10 to 3.13 and builds these docs.
