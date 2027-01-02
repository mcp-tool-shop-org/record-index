# Contributing to record-index

## Prerequisites

- Python 3.11+ (tested on 3.11 and 3.13 in CI; `requires-python = ">=3.11"`)
- [uv](https://docs.astral.sh/uv/) (`uv.lock` pins dev/test/build tooling)
- Node.js 22+ (for `site/` and `@dogfood-lab/atlas` boundary checks)

## Setup

```bash
uv sync --locked
```

## Verification before submitting a pull request

Run the full check suite from the repository root:

```bash
uv run --no-sync ruff check .
uv run --no-sync mypy record_index
uv run --no-sync python -m pytest tests -q -W error
npx --yes @dogfood-lab/atlas@1.28.0 check
```

If you modify files, directories, or boundaries under `record_index/`, `tests/`, `fuzz/`, `site/`, or `.github/`, regenerate the Atlas map and re-check:

```bash
npx --yes @dogfood-lab/atlas@1.28.0 map
npx --yes @dogfood-lab/atlas@1.28.0 check
```

If you modify `site/`:

```bash
cd site
npm ci
npm run build
npm run test:a11y
```

## Architecture & Packaging Invariants

1. **Zero runtime dependencies:** `record_index/` uses Python standard library modules only (`dependencies = []` in `pyproject.toml`). `tests/test_packaging.py` enforces this via AST inspection of every module in `record_index/`.
2. **Read-only corpus contract:** `record_index/` never modifies the markdown decision record it indexes. An autouse fixture in `tests/conftest.py` hashes both fixture corpora before and after every test.
3. **Full declarations, no hidden defaults:** Every convention field in `Conventions` must be declared explicitly by the consuming record repository.
4. **Determinism & closed resources:** `build()` produces deterministic SQLite + FTS5 indexes; all SQLite connections must be closed cleanly (`pytest -W error` treats `ResourceWarning` as a test failure).

## Security

Please report vulnerabilities privately as described in [SECURITY.md](SECURITY.md) rather than opening a public issue.
