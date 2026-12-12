# eurofin

Analyse des données financières des sociétés cotées européennes à partir des
rapports ESEF/XBRL publiés sur [filings.xbrl.org](https://filings.xbrl.org).

## Installation

Prérequis : [uv](https://docs.astral.sh/uv/) (il installe lui-même Python 3.12).

```powershell
uv sync
```

## Utilisation

```powershell
uv run jupyter lab notebooks/01_prototype_vinci.ipynb   # prototype Vinci
uv run pytest                                           # tests
uv run ruff check . ; uv run ruff format .              # lint + formatage
```

## Structure

- `src/eurofin/filings.py` : appels à l'API filings.xbrl.org et lecture des faits xBRL-JSON
- `notebooks/` : prototypes exploratoires
- `tests/` : tests unitaires (sans réseau)

## Licence

MIT
