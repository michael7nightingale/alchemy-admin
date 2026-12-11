# Разработка

```bash
uv sync
```

## Проверки

```bash
uv run ruff check . && uv run ruff format --check .
```

```bash
uv run ty check
```

```bash
uv run pytest --cov=alchemy_admin --cov-report=term-missing
```

Серверы включаются переменными, их данные стираются:

```bash
ADMIN_TEST_POSTGRES=postgresql+asyncpg://user:pass@localhost/test uv run pytest
```

Так же работают `ADMIN_TEST_MYSQL=mysql+aiomysql://...` и `ADMIN_TEST_REDIS=redis://...`.

| Файл | Что проверяет |
|---|---|
| `test_admin.py` | вход, CRUD, inline, файлы на FastAPI+async и Litestar+sync |
| `test_features.py` | действия, фильтры, импорт, история, поиск |
| `test_config.py` | типизированная настройка |
| `test_scale.py` | вложенные inline, массовое редактирование, запросы |
| `test_schemas.py` | `auto_register` на неудобных схемах и обход всех страниц |
| `test_hardening.py` | лимиты, сессии, конфликты, скрытые связи, файлы |
| `test_security.py` | доступ к строкам, права, CSRF, XSS |
| `test_flexibility.py` | составные ключи, UUID, SQLModel, вторая база, SSO, S3 |
| `test_units.py` | разбор типов |
| `test_browser.py` | JavaScript в настоящем браузере |

## Документация

```bash
uv run zensical serve
```

```bash
uv run zensical build --clean
```

## Устройство `alchemy_admin/`

| Модуль | Что внутри |
|---|---|
| `app.py` | объект `Admin`: настройки, маршруты, меню, рендер |
| `handlers/` | обработчики запросов по разделам |
| `views/options.py` | все настройки `ModelView` |
| `views/config.py` | превращение настроек в поля, макет и фильтры |
| `views/listing.py`, `views/model.py`, `views/inline.py` | запросы списка, права и действия, inline |
| `forms.py`, `fields.py` | сохранение форм и типы колонок |
| `config.py`, `filters.py`, `actions.py` | публичные кирпичи настройки |
| `auth.py`, `security.py` | вход, лимиты, сессии |
| `storage.py`, `importexport.py`, `audit.py` | файлы, импорт, история |

Вся работа с базой это sync-функции с `Session`: `db.py` запускает их через `run_sync` или в потоке.

## Релиз

1. Обновите `__version__` и `CHANGELOG.md`.
2. Создайте тег `vX.Y.Z` и отправьте его. Workflow `release` прогонит CI, соберёт пакет,
   опубликует его в PyPI и создаст релиз на GitHub.

Для публикации в PyPI один раз настраивается trusted publishing (токены не нужны):
проект `alchemy-admin`, владелец `michael7nightingale`, репозиторий `alchemy-admin`,
workflow `release.yml`, окружение `pypi`.
