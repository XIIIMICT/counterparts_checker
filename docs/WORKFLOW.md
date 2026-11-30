# Workflow (environment, quality, process)

## Environment

Python 3.15.x (`requires-python = "==3.15.*"`); CI and the production image pin **3.15.2** exactly, while local development only needs any 3.15.x — the same `uv.lock` is used everywhere. Package manager and runner — **uv** plus **just**. The CLI runs directly from `src/` (flat imports, `pythonpath = ["src"]`) or in Docker Compose via the `checker` service.

1. Copy `config.example.yaml` to `config.yaml` and fill in the DaData account tokens/secrets. `config.yaml` is git-ignored; DaData settings do not use `.env` (the justfile does enable `dotenv-load` for optional env overrides).
2. Install dependencies: `just deps` (`uv sync`).
3. Run: `just run-local --file data/КА_для_проверки.xlsx` or `just run --file data/КА_для_проверки.xlsx` (Docker). Without `--file`, all spreadsheets in `data/` are processed; `--all` is a no-op for that default.
4. Install hooks once per clone: `just hooks` (`prek install`).

`UV_SYSTEM_CERTS=1` is exported by the justfile: uv verifies through the system certificate store, which carries the corporate CA. The only narrow exception is `--allow-insecure-host pypi.org` / `files.pythonhosted.org` in the Docker `deps` stage. Don't reintroduce `UV_INSECURE_HOST` or global SSL disabling.

## Quality (what we check before delivery)

| What | Command |
|---|---|
| Lint | `uv run ruff check` |
| Format | `uv run ruff format` |
| Types | `uv run ty check` |
| Tests | `just test` (`uv run pytest -q --cov=src`) |
| Everything at once | `just check` (format + check + types, then tests) |

- `ruff` 0.17.6 with `select = ["ALL"]` and explicit exclusions in `pyproject.toml`: Russian text in code literals is allowed (`RUF001` is ignored), docstrings are optional (`D1xx`), TODO markers need no author (`TD002/003`, `FIX002`). `line-length = 120`, `target-version = py315`, formatting — LF, double quotes.
- `ty` 0.0.114 is the type checker (not mypy). Type errors are a red flag.
- `pytest` 9.2.0 + `pytest-cov` 7.1.0: `testpaths = ["tests"]`, `pythonpath = ["src"]`, `filterwarnings = ["error"]` — an unexpected warning fails the suite. Coverage is branch-mode; the regression floor is **80** and the measured baseline is **92%** (157 tests). The floor is a guard, not a target.
- All tests are hermetic: HTTP clients are stubbed, spreadsheets are built in `tmp_path`, and the one `.xlsb` sample is checked in at `tests/fixtures/any_sheets.xlsb`. Never put developer-specific absolute paths in file I/O or read production data. `QueryCache` connections must be closed (use the `cache` fixture in `tests/test_fetch.py` or a `with` block) — otherwise `filterwarnings = ["error"]` turns the `ResourceWarning` into a failure.
- Touched behaviour or config means `docs/ALGORITHM.md` and `docs/WORKFLOW.md` are updated in the same change.

## Pre-commit (prek)

Root `prek.toml`: local hooks `ruff format`, `ruff check --fix`, `ty check` (all `uv run`, `require_serial`, **staged files only**), plus `uv lock` when `pyproject.toml` changes. Builtin hooks: large files, merge conflicts, YAML, end-of-file, trailing whitespace, `mixed-line-ending --fix=lf`, byte-order marker.

**Hook policy (maintainer decision, 2026-11-25, shared with `excel_loader`):** every static checker runs on staged files at commit and on the whole tree in CI. No `manual` stage — the old parallel-agent stashing rationale is superseded by this rule. If a hook modifies files, review the diff and commit again.

Line endings are LF and encoding is UTF-8 without BOM: prek normalizes on commit, `.gitattributes` (`* text=auto eol=lf`) does the same at git level, and `ruff.format.line-ending = "lf"`.

## Tests and CI

`.github/workflows/`:

- `ci.yaml` — single CI entry point (push/PR to `main`, manual dispatch, reusable via `workflow_call`).
  - `config` — `rhysd/actionlint:1.7.12` and `docker compose config --quiet`.
  - `quality` — `uv sync --locked`, `ruff check`, `ruff format --check`, `ty check`.
  - `tests` — `pytest` with branch coverage and JUnit XML; reports uploaded as `test-reports` (7 days).
  - `dependencies` — `uv lock --check` plus `actions/dependency-review-action@v5` (`fail-on-severity: moderate`) on PRs.
  - `secrets` — `gitleaks/gitleaks-action@v3` over the **full history** (`fetch-depth: 0`); findings are reported, never silenced. There is no `.gitleaks.toml` yet — create one with a written reason only for a confirmed false positive.
  - `production` — builds the `prod` image, runs `compileall` and `src/main.py --help` inside it, exports the tested image on `v*` tags.
  - `required` — named **`CI required`**, fails unless every job above succeeded. Configure this as the required branch-protection check; there are no path filters that leave it pending.
  - Exact action pins: `actions/checkout@v7`, `astral-sh/setup-uv@v10.4.0` (`python-version: "3.15.2"`, `enable-cache`, `cache-dependency-glob: uv.lock`), `actions/upload-artifact@v7`, `actions/dependency-review-action@v5`, `docker/setup-buildx-action@v4`, `docker/build-push-action@v7`, `gitleaks/gitleaks-action@v3`. Release/analysis workflows add `actions/download-artifact@v8`, `docker/login-action@v4` and `github/codeql-action/{init,analyze}@v4`. Runners: `ubuntu-24.04`.
- `codeql.yaml` — CodeQL for `python` and `actions` on pushes/PRs to `main` plus a weekly scan. A visibility job queries GitHub API and analyses **only public repositories**; a failed query fails the workflow, a private repo skips analysis.
- `docker-release.yaml` — on `vMAJOR.MINOR.PATCH` tags: run `ci.yaml` via `workflow_call`, then publish the **same image that passed CI** to `ghcr.io/<owner>/counterparts_checker` with the version and the full commit SHA.
- `nightly.yaml` — daily at 03:47 UTC plus manual dispatch; **no job is a required check**. `security` exports the locked runtime environment and runs `pip-audit` **report-only** (status + JSON as artifacts); `dependency-freshness` reports outdated locked packages; `production-image` rebuilds the image with a separate GHA cache scope and smoke-checks it. Promotion of any report-only job to a gate requires triaging its baseline first.
- `dependabot.yaml` — weekly updates for `github-actions`, `docker`, `docker-compose` and `uv`; patch updates are ignored.

Keep `just check` green locally before pushing.

## Docker

`Dockerfile` is multi-stage: `ghcr.io/astral-sh/uv:python3.15-alpine` builds a frozen, dev-free virtualenv; `python:3.15.2-alpine` is the runtime. The app runs as `appuser`. `compose.yaml` defines the `checker` service, mounting `./data` at `/app/data` and `./config.yaml` read-only. `just build` builds it, `just run --file ...` runs the CLI in it. The image is not the only supported way to run the project.

`.dockerignore` is deny-all as well: `pyproject.toml`, `uv.lock`, `src/*.py` **and `config.example.yaml`** must stay whitelisted, otherwise the `prod` stage's `COPY config.example.yaml` fails the build. A successful build is smoke-tested in `ci.yaml` with `compileall` and `src/main.py --help`.

## Git process

```
main        ← only branch; stable releases, tags vX.Y.Z
```

1. Keep branches short-lived (`fix/<short>`, `feat/<short>`) if a change needs isolation; merge into `main` only after green checks and user confirmation (squash).
2. Commits — conventional commits: `type(scope): short summary`. Types: `feat`/`fix`/`refactor`/`docs`/`test`/`chore`; body with `Why:` / `What:` / `Verified:` in 3–10 lines.
3. **Don't commit or push without an explicit user request.** Check `git status` and the current branch first.
4. Never commit `config.yaml`, `data/`, caches or any real DaData token.

### Checklist before delivery

- [ ] `just check` green (ruff format/check, ty, tests with coverage);
- [ ] `AGENTS.md` and the relevant file in `docs/` updated for the new behaviour;
- [ ] debug files removed, no secrets or production data staged;
- [ ] `git status` and the current branch checked before git operations.

## Language

| What | Language | Why |
|---|---|---|
| Identifiers, function/variable names | EN | already the case |
| Code comments and docstrings | EN | agents read them; one language beats a mixed one |
| Commit messages | EN | conventional commits; body Why/What/Verified — EN |
| Agent documentation (`AGENTS.md`, `docs/*`) | EN | hot path: re-read on every task |
| Product docs (`README.md`, `config.example.yaml`) | RU | the product is for Russian users — content, never translate |
| CLI help/error strings | EN (current) | argparse messages are already English; keep this surface consistent |

## Working principles

- **Minimal changes:** edit existing files, don't add entities without need; follow the file's style.
- **Verify after changes:** `just check`; changed pipeline behaviour — run the relevant `tests/test_*.py`.
- **Documentation is part of the change:** changed behaviour, mapping or config — update `docs/ALGORITHM.md` and/or this file.
- **Git hygiene:** don't revert other people's changes; never force-add ignored paths.
