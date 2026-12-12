# alchemy-admin

[![CI](https://github.com/michael7nightingale/alchemy-admin/actions/workflows/ci.yml/badge.svg)](https://github.com/michael7nightingale/alchemy-admin/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/alchemy-admin.svg)](https://pypi.org/project/alchemy-admin/)
[![Python](https://img.shields.io/pypi/pyversions/alchemy-admin.svg)](https://pypi.org/project/alchemy-admin/)
[![Docs](https://img.shields.io/badge/docs-online-blue.svg)](https://michael7nightingale.github.io/alchemy-admin/)
[![License](https://img.shields.io/github/license/michael7nightingale/alchemy-admin.svg)](https://github.com/michael7nightingale/alchemy-admin/blob/main/LICENSE)

A modern admin panel for **SQLAlchemy 2** (sync and async) on **FastAPI**, **Litestar**, and **Starlette**, styled after [django-unfold](https://github.com/unfoldadmin/django-unfold). Zero frontend build step, zero external CDNs.

<!-- Uncomment after adding a screenshot to docs/assets/ (absolute URL is required for PyPI):
![alchemy-admin screenshot](https://raw.githubusercontent.com/michael7nightingale/alchemy-admin/main/docs/assets/screenshot.png)
-->

## Quick Example

```python
from fastapi import FastAPI
from alchemy_admin import Admin, ListColumn, ModelView


class ProductView(ModelView[Product]):
    list_display = [
        ListColumn(Product.name, subtitle=Product.sku),
        ListColumn(Product.price, style="money", suffix=" $"),
        Product.category,
    ]
    list_filter = [Product.status, Product.category, Product.price, Product.created_at]


app = FastAPI()

admin = Admin(engine, secret_key=SECRET, authenticate=check_user)
admin.register(ProductView)
admin.auto_register(Base)  # register remaining models automatically
admin.mount(app, "/admin")
```

For **Litestar**:

```python
from litestar import Litestar

app = Litestar([admin.litestar_handler("/admin")])
```

## Features

- **List views:** search, filters of all types (enum, boolean, range, date range, relations with server-side search), tabs, inline table editing, drag-and-drop ordering, and expandable detail rows.
- **Forms:** tabs, collapsible sections, multi-column rows, nested inline forms, WYSIWYG editor, tags, file uploads (local disk and S3), conditional fields (`show_if`), and optimistic concurrency protection.
- **Actions & Dashboard:** bulk, row, detail, and toolbar actions (with parameter forms), Chart.js dashboard, `Ctrl+K` command palette, custom pages, audit history, and CSV/JSON import & export.
- **Typed configuration:** columns and filters are declared using SQLAlchemy model attributes with full IDE autocomplete; typos fail fast at startup.
- **Security by default:** authentication is required, with built-in CSRF protection, role-based permissions, row-level scoping (`get_query`), login rate limiting, and strict CSP.

## Installation

Requires Python 3.10+ and SQLAlchemy 2.0.25+. Install your database driver (`asyncpg`, `psycopg`, `aiosqlite`, etc.) separately.

```bash
uv add alchemy-admin
# or
pip install alchemy-admin
```

Optional extras:

- `alchemy-admin[fastapi]` — FastAPI integration
- `alchemy-admin[litestar]` — Litestar integration
- `alchemy-admin[redis]` — `RedisSessionStore` and `RedisRateLimiter` for multi-worker deployments
- `alchemy-admin[s3]` — `S3Storage` powered by `boto3`

Install the latest version from `main`:

```bash
uv add git+https://github.com/michael7nightingale/alchemy-admin
```

## Documentation

Full documentation is available at [michael7nightingale.github.io/alchemy-admin](https://michael7nightingale.github.io/alchemy-admin/):

- [Quickstart](https://michael7nightingale.github.io/alchemy-admin/quickstart/)
- [User Guide: lists, filters, forms, permissions, files](https://michael7nightingale.github.io/alchemy-admin/guide/list/)
- [Production Checklist](https://michael7nightingale.github.io/alchemy-admin/deployment/)
- [API Reference](https://michael7nightingale.github.io/alchemy-admin/reference/api/)
- [Roadmap](https://michael7nightingale.github.io/alchemy-admin/roadmap/)

## Local Demo

```bash
git clone https://github.com/michael7nightingale/alchemy-admin.git
cd alchemy-admin
uv sync
uv run uvicorn examples.fastapi_app:app --reload
```

Open `http://localhost:8000/admin/`. See [examples/shared.py](https://github.com/michael7nightingale/alchemy-admin/blob/main/examples/shared.py) for a full showcase of available options.

## Development

```bash
uv sync
uv run pytest
uv run ty check
uv run ruff check .
```

See the [Development Guide](https://michael7nightingale.github.io/alchemy-admin/development/) and [CONTRIBUTING.md](https://github.com/michael7nightingale/alchemy-admin/blob/main/CONTRIBUTING.md) for details. Release notes are in [CHANGELOG.md](https://github.com/michael7nightingale/alchemy-admin/blob/main/CHANGELOG.md), and the security policy is in [SECURITY.md](https://github.com/michael7nightingale/alchemy-admin/blob/main/SECURITY.md).

## Licenses

Licensed under the [MIT License](https://github.com/michael7nightingale/alchemy-admin/blob/main/LICENSE). Bundled layout/CSS from django-unfold, the Inter font, Material Symbols icons, Chart.js, and Trix are distributed under their respective licenses — see [THIRD_PARTY_NOTICES.md](https://github.com/michael7nightingale/alchemy-admin/blob/main/THIRD_PARTY_NOTICES.md).