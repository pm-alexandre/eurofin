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

## Tour notebook

`notebooks/eurofin_tour.ipynb` is generated and run by a script, so that GitHub and Colab show
real outputs. Regenerate it after a user-facing change (it needs matplotlib and the network):

```powershell
uv run --with matplotlib python scripts/make_tour_notebook.py
```

## Demo GIF

The GIF in the README is rendered from the real CLI output; regenerate it when the output changes:

```powershell
uv run python scripts/make_demo_gif.py                    # docs/assets/demo.gif
uv run python scripts/make_demo_gif.py --set registries   # docs/assets/registries.gif
```

## Releasing to PyPI

Publishing is automatic and needs no password or token (PyPI "trusted publishing"):

1. Set the version in `pyproject.toml` (`uv version 0.2.0`), `src/eurofin/__init__.py` and
   `server.json` (the MCP registry entry, twice) and move the `[Unreleased]`
   entries of `CHANGELOG.md` under that version; merge.
2. On GitHub: **Releases → Draft a new release**, tag `v0.2.0` (the version with a `v`),
   then **Publish release**.
3. The `Release` workflow runs the tests, checks that the tag matches the version, builds the
   package and uploads it to PyPI.

4. Once the version is on PyPI, move the Claude plugin to it: set it in
   `plugins/eurofin/pyproject.toml` (twice) and `.claude-plugin/plugin.json`, run `uv lock` in
   `plugins/eurofin/`, then `claude plugin validate plugins/eurofin --strict --profile directory`.

## Conventions

- Conventional commits (`feat:`, `fix:`, `docs:`, `test:`, `chore:`), one branch per feature.
- `CHANGELOG.md` follows Keep a Changelog.
- CI (GitHub Actions) runs ruff, mypy, the tests on Python 3.10 to 3.13 and builds these docs.

## Home page

The site's home page is `overrides/home.html`, with its style and behaviour in
`docs/assets/home/`. Its figures and countries come from eurofin itself. Write them again when
newer annual reports are out or a country changes:

```bash
uv run python scripts/make_site_data.py --offline   # report ids written in the script, from the cache
uv run python scripts/make_site_data.py             # latest reports, needs the network
uv run python scripts/make_site_map.py              # borders, only when a country is added
uv run python scripts/make_lookup_data.py           # figures of the lookup page (not committed)
```

The "as published" lines at the top (`Ventas`, `Liikevaihto`...) were read by hand in each
annual report: check the report again before changing one.

The page can show amounts in another currency, with the European Central Bank's rates (the
period's average, or the closing rate for a balance sheet). Both data commands download these
rates. This conversion exists only on the page: eurofin returns the currency of the report.
