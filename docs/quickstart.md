# Быстрый старт

## Установка

Пакет ещё не опубликован в PyPI. Поставьте его из исходников или собранного wheel:

```bash
uv add /путь/к/alchemy-admin
```

```bash
uv build && pip install dist/alchemy_admin-0.1.0-py3-none-any.whl
```

Дополнения: `alchemy-admin[fastapi]`, `[litestar]`, `[redis]`, `[s3]`.

Нужен Python 3.10+. Драйвер базы (`asyncpg`, `aiosqlite`, `psycopg`) ставится отдельно.

## FastAPI и async SQLAlchemy

```python
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import create_async_engine

from alchemy_admin import Admin, ModelView, SimpleAuth

from .models import Base, Product

engine = create_async_engine("postgresql+asyncpg://user:pass@localhost/shop")
app = FastAPI()


class ProductView(ModelView[Product]):
    list_display = [Product.name, Product.price, Product.created_at]


admin = Admin(engine, secret_key="длинная случайная строка", authenticate=SimpleAuth("admin", "пароль"))
admin.register(ProductView)
admin.mount(app, "/admin")
```

## Litestar и sync SQLAlchemy

```python
from litestar import Litestar
from sqlalchemy import create_engine

engine = create_engine("sqlite:///shop.db")
admin = Admin(engine, secret_key=SECRET, authenticate=check_user)
admin.register(ProductView)
app = Litestar([admin.litestar_handler("/admin")])
```

Вместо engine можно передать `sessionmaker` или `async_sessionmaker` со своими настройками.

## Все модели сразу

```python
admin.register(ProductView)  # настроенные вручную
admin.auto_register(Base, exclude=(Secret,), category="Данные")  # остальные
```

`auto_register` понимает наследование таблиц, связи на себя, составные ключи, `column_property`
и `lazy="raise"`. Если адрес модели занят (например, `Page`), он получает суффикс: `pages-2`.

## Подписи записей

Для связей и заголовков берётся `__admin_label__()`, затем `__str__`, затем поле
`name`, `title`, `label`, `email` или `username`. Можно переопределить `ModelView.label(obj)`.

```python
class Product(Base):
    def __str__(self) -> str:
        return self.name
```

## Демо

```bash
uv venv && uv pip install -e ".[dev]"
```

```bash
ADMIN_LANG=ru .venv/bin/uvicorn examples.fastapi_app:app --reload
```

Откройте `http://localhost:8000/admin/`. Без переменной `ADMIN_PASSWORD` демо работает без логина.
