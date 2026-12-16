# Changelog

The format is based on [Keep a Changelog](https://keepachangelog.com/en/), and this project adheres to [Semantic Versioning](https://semver.org/).
Before 1.0, breaking changes may occur in minor versions.

## [0.1.2] - 2026-12-16

### Added

- Support `async` `dashboard` callbacks (including `functools.partial` and async callables) on async SQLAlchemy engines using a single `AsyncSession`, and fail fast with `TypeError` when paired with a sync engine.

## [0.1.1] - 2026-12-11

### Fixed

- Records returned 404 when a UUID primary key was wrapped in a `TypeDecorator` (e.g. `UUIDBase` from `advanced-alchemy`).
- `TypeDecorator` over `DateTime(timezone=True)` received naive datetimes.
- Records with an enum primary key failed to open.
- Pluralized model names received duplicate suffixes (e.g. "Settingses").

## [0.1.0] - 2026-12-11

Initial release.

- Admin panel for SQLAlchemy 2 (sync and async) on FastAPI, Litestar, and Starlette with a django-unfold interface.
- Typed configuration for list views, filters, forms, tabs, and inline forms (including nested inlines).
- Actions, bulk editing, CSV/JSON import and export, audit history, dashboard, and `Ctrl+K` command palette.
- Required authentication, role-based permissions, row-level scoping, CSRF, CSP, login rate limiting, session revocation, and Redis backends.
- Built-in `en` and `ru` localizations.
- Saved filters, column visibility toggles, unsaved changes warning, optimistic concurrency conflict detection, and orphaned file cleanup.
- Tested on Python 3.10–3.14, SQLAlchemy 2.0.25 and 2.1, SQLite, PostgreSQL 16, and MySQL 8.4.