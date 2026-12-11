# alchemy-admin

[![CI](https://github.com/michael7nightingale/alchemy-admin/actions/workflows/ci.yml/badge.svg)](https://github.com/michael7nightingale/alchemy-admin/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/alchemy-admin)](https://pypi.org/project/alchemy-admin/)
[Документация](https://michael7nightingale.github.io/alchemy-admin/)

Админка для **SQLAlchemy 2** (sync и async) на **FastAPI**, **Litestar** и **Starlette**
с интерфейсом [django-unfold](https://github.com/unfoldadmin/django-unfold). Без сборки фронтенда и без CDN.

```python
from alchemy_admin import Admin, ListColumn, ModelView


class ProductView(ModelView[Product]):
    list_display = [
        ListColumn(Product.name, subtitle=Product.sku),
        ListColumn(Product.price, style="money"),
        Product.category,
    ]
    list_filter = [Product.status, Product.category, Product.price, Product.created_at]


admin = Admin(engine, secret_key=SECRET, authenticate=check_user)
admin.register(ProductView)
admin.auto_register(Base)  # остальные модели

admin.mount(app, "/admin")  # FastAPI / Starlette
app = Litestar([admin.litestar_handler("/admin")])  # Litestar
```

## Возможности

- Список: поиск, фильтры всех типов, вкладки, правка в таблице, перетаскивание.
- Формы: вкладки и секции, inline-строки, WYSIWYG, теги, файлы (диск и S3), условные поля.
- Действия, дашборд с графиками, поиск по Ctrl+K, свои страницы, история, импорт и экспорт.
- Настройка атрибутами моделей с подсказками IDE; опечатки падают при запуске.
- Авторизация обязательна, CSRF, права по ролям, ограничение строк, CSP.

## Установка

```bash
uv add alchemy-admin
```

Свежая версия из `main`: `uv add git+https://github.com/michael7nightingale/alchemy-admin`.

Python 3.10+, SQLAlchemy 2.0.25+. Дополнения: `[fastapi]`, `[litestar]`, `[redis]`, `[s3]`.
Статус: 0.1.

## Демо

```bash
uv sync
```

```bash
ADMIN_LANG=ru uv run uvicorn examples.fastapi_app:app --reload
```

`http://localhost:8000/admin/`. Все настройки показаны в [examples/shared.py](examples/shared.py).

## Документация

```bash
uv run zensical serve
```

Исходники в [docs/](docs/index.md): [быстрый старт](docs/quickstart.md),
[руководство](docs/guide/list.md), [продакшен](docs/deployment.md), [план развития](docs/roadmap.md).

## Проверки

```bash
uv run pytest
```

```bash
uv run ty check
```

Подробности в [docs/development.md](docs/development.md).

## Участие

[CONTRIBUTING.md](CONTRIBUTING.md) · [CHANGELOG.md](CHANGELOG.md) · [SECURITY.md](SECURITY.md)

## Лицензии

Код под [MIT](LICENSE). Вёрстка и CSS из django-unfold, шрифт Inter, иконки Material Symbols,
Chart.js и Trix идут под своими лицензиями: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
