# Разработка

```bash
uv venv && uv pip install -e ".[dev,docs]"
```

## Тесты

```bash
.venv/bin/python -m pytest
```

```bash
.venv/bin/python -m pytest --cov=alchemy_admin --cov-report=term-missing
```

```bash
.venv/bin/mypy alchemy_admin examples/shared.py
```

PostgreSQL (база будет очищена):

```bash
ADMIN_TEST_POSTGRES="postgresql+asyncpg://user:pass@localhost/test_db" .venv/bin/python -m pytest
```

| Файл | Что проверяет |
|---|---|
| `test_admin.py` | вход, CRUD, inline, файлы на FastAPI+async и Litestar+sync |
| `test_features.py` | действия, фильтры, импорт, история, поиск, параллельное редактирование |
| `test_config.py` | типизированная настройка |
| `test_flexibility.py` | составные ключи, UUID, SQLModel, вторая база, SSO, S3 |
| `test_security.py` | доступ к строкам, права, CSRF, XSS |
| `test_units.py` | разбор типов и мелкие функции |

JavaScript тестами не покрыт, его проверяют вручную в браузере.

## Документация

```bash
.venv/bin/zensical serve
```

```bash
.venv/bin/zensical build --clean
```

Сайт собирается в `site/`. Настройка в `mkdocs.yml`.

## Устройство

`app.py` (объект `Admin`), `handlers.py` (запросы), `views.py` (`ModelView`), `forms.py`
(сохранение), `fields.py` (типы), `config.py`, `filters.py`, `actions.py`, `auth.py`,
`storage.py`, `importexport.py`. Вся работа с базой это sync-функции с `Session`:
`db.py` запускает их через `run_sync` или в потоке.
