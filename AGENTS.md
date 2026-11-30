# AGENTS.md — counterparts_checker

Cheat sheet for agents. Read only the section you need; details — in `docs/*`.

## What it is

A batch CLI that normalizes counterparties via DaData. One process (`src/main.py`) reads a spreadsheet, builds INN/OGRN queries, calls `findById/party`, caches the answers in SQLite, and writes four sheets into an `.xlsx` workbook.

- Python 3.15.x (CI/Docker pin 3.15.2; **uv**), pandas/openpyxl/python-calamine, `httpx2`, `py-yaml12`. Main code — flat modules in `src/`.
- No database connection in the CLI: `src/schema.sql` documents the target `dict.counterparts_` DDL for the data team, nothing applies it.
- Settings — `config.yaml` (template `config.example.yaml`). Real tokens live only in the local, git-ignored file.
- Behaviour is frozen by `docs/ALGORITHM.md` — change the spec together with the code.

## Commands

| What | Command |
|---|---|
| Install dependencies | `just deps` |
| Lint | `uv run ruff check` |
| Format | `uv run ruff format` |
| Types | `uv run ty check` |
| Tests with coverage | `just test` |
| Everything at once | `just check` |
| Install git hooks | `just hooks` (`prek install`) |
| Run locally | `just run-local --file data/example.xlsx` |
| Run in Docker | `just run --file data/example.xlsx` |
| Build the image | `just build` |

CLI: `--file <path>` is relative to the current directory; without it all `.xlsx/.xlsb/.csv` in `data/` are processed. `--out` is a file or a directory; without it the result is `<stem>.xlsx` next to the input. `--config` overrides `config.yaml`.

## Landmines (critical!)

1. **`.gitignore` is deny-all with a whitelist.** A new root file or folder does not reach git until `!path` is added. `config.yaml`, `data/` and caches are intentional exclusions — never force-add them.
2. **`config.yaml` contains real DaData tokens.** It is git-ignored and gitleaks scans the full history in CI. Only `config.example.yaml` with placeholders belongs in the repository.
3. **`DADATA_VERIFY = False` in `src/config.py` is deliberate.** The production network goes through a corporate MITM proxy/private CA; the stock `dadata` package cannot pass `verify`, so `src/dadata_client.py` uses `httpx2`. Don't switch to `httpx`/PyYAML or enable verification without a working CA bundle — `test_dadata_client.py` pins the current contract.
4. **Everything read from a source is text.** Leading zeros in INN/OGRN/KPP survive only when the source stores them as text; the code never restores them or pads numbers. Validity rules: INN digits, length ≤ 12; OGRN digits, length ≤ 15 (empty allowed); KPP length exactly 9.
5. **`comparison` column order is part of the contract:** all source columns with the `raw_` prefix, then service columns, then configured `fields`. Service names and the `raw_` prefix are reserved in config; `found_by_ogrn` and `inn_ogrn_match` are omitted entirely when the source has no `ogrn` column. No ID/timestamp columns — PostgreSQL fills them.
6. **Values in `fields` are written verbatim.** No `MAIN → true` conversion, no date parsing. A cache hit skips the request (and keeps `found_count = 0`), but `found_by_*` reports the honest count from the query that actually found the party.
7. **Accounts rotate only on 401/402/403.** When all accounts are exhausted the value gets an `error` row in `dadata` and the run continues; failed requests are never cached.
8. **`.xlsb` is read-only; output is always `.xlsx`.** A pre-existing `<stem>.xlsx` is replaced. If the target is locked, sheets are written to `<stem> — копия.xlsx` and the real path is returned.
9. **SQLite cache lives beside the first input file** (`cache.sqlite`, then `cache_.sqlite`, ... if busy or with a wrong schema). It is ignored by git and may contain business data.
10. **Modules are flat:** `pythonpath = ["src"]`, imports are `from excel import ...`, not package imports. New source modules must stay in `src/` and use the same style.
11. **`tests/fixtures/any_sheets.xlsb` is the only .xlsb fixture.** Tests must stay hermetic — no developer temp paths, no real DaData calls (clients are stubbed), no production workbooks. `filterwarnings = ["error"]` is on; unclosed `QueryCache` connections fail the suite, so use the `cache` fixture or a `with` block.
12. **Prek runs every static checker on staged files** (`require_serial`); CI runs them on the whole tree. There is no `manual` stage — that decision was retired on 2026-11-25.
13. **`CI required` from `ci.yaml` is the only branch-protection check.** Nightly jobs are report-only and never gate. Tags `vMAJOR.MINOR.PATCH` publish the exact image that passed CI to GHCR.
14. **Docker is a run option, not the only one.** The image runs as `appuser`, mounts `./data` and `./config.yaml:ro`; the `prod` stage is pinned to Python 3.15.2, matching CI. `.dockerignore` is deny-all — keep `config.example.yaml` whitelisted or the `COPY` fails the build.
15. **Only `main` exists.** No `dev`/`ci` branch filters — a new workflow that targets those branches silently never runs.

## Working rules

- **Don't commit or push without an explicit user request.** Before git operations check `git status` and the current branch.
- **Before delivery:** `just check` green. Fix `ruff`/`ty` findings in code; add ignores only when a fix would hurt correctness.
- **Docstring policy:** D100–D107 are ignored in `pyproject.toml`. Write a docstring for a non-obvious contract or a decision, not to satisfy a linter.
- **uv TLS:** `UV_SYSTEM_CERTS=1` is set in the justfile. Don't reintroduce global SSL disabling; the corporate CA comes from the system store.
- **Documentation is part of the change:** behaviour/config changes update `docs/ALGORITHM.md` and/or `docs/WORKFLOW.md`. Write landmines here immediately.
- **Minimal changes:** follow the existing file style, don't add entities without need.

## Documentation

- `docs/ALGORITHM.md` — canonical pipeline specification (input sheet, queries, DaData, comparison, edge cases).
- `docs/WORKFLOW.md` — environment, quality gates, prek, tests, CI/CD, Docker, git process, language rules.
- `README.md` — user-facing Russian guide to CLI, config and output.

**When behaviour changes, update the relevant file in `docs/` — that's a requirement, not a wish.**

## Language

Identifiers, code comments, commit messages and agent docs — English. User-facing CLI text and product documentation (`README.md`, `config.example.yaml`) — Russian, never translated.
