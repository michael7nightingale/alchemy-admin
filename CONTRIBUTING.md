# Contributing

Thanks for contributing! Bug fixes, tests, documentation improvements, and translations are all welcome.

## Setup

Requires Python 3.10+ and [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run pre-commit install
```

## Before Opening a Pull Request

```bash
uv run ruff check . && uv run ruff format --check . && uv run ty check && uv run pytest
```

Browser tests use an installed Chrome or Chromium (`uv run playwright install chromium`) and are skipped if unavailable. Database/Redis integration tests are enabled via `ADMIN_TEST_POSTGRES`, `ADMIN_TEST_MYSQL`, and `ADMIN_TEST_REDIS` (warning: these test databases and Redis instances are wiped during runs).

## Guidelines

- Bug fixes must include a test that fails without the fix.
- New features must include tests, documentation in `docs/guide/`, and an entry in `CHANGELOG.md`.
- JavaScript changes must include a scenario in `tests/test_browser.py`.
- All UI strings must go through `t(...)` with translations in `alchemy_admin/i18n.py`.
- No frontend build step, external CDNs, or inline scripts. Do not edit `static/unfold/` or `static/vendor/`.
- Every route must check permissions, every POST must verify CSRF, and records must be queried through `get_query`.

## Project Layout

See [docs/development.md](docs/development.md).

## Commits

Use short [Conventional Commits](https://www.conventionalcommits.org/) titles: `feat:`, `fix:`, `docs:`, `refactor:`, `test:`.

Do not report security vulnerabilities in public issues — see [SECURITY.md](SECURITY.md).