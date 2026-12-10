# alchemy-admin: контекст для агента

Админка для SQLAlchemy 2.x (sync/async) на FastAPI и Litestar, интерфейс django-unfold. См. README.md.

Документация в `docs/` (сборка `.venv/bin/zensical build --clean`), план задач в `docs/roadmap.md`.
При изменении поведения обновляй страницу руководства.

## Устройство (`alchemy_admin/`)

- `app.py` объект `Admin`: настройки, роуты, меню, рендер. `handlers.py` обработчики запросов.
- `config.py` типизированные настройки (`ListColumn`, `FormField`, `Section`, `Tab`, валидаторы).
- `views.py` `ModelView`, `Inline`, запросы списка. `forms.py` разбор и сохранение форм.
- `fields.py` типы колонок и `Widget`. `filters.py`, `actions.py`, `auth.py`, `audit.py`,
  `storage.py`, `importexport.py`, `sanitize.py`, `i18n.py`.
- `db.py` один путь для sync и async: функции с `Session`, для async через `run_sync`.
- `theme.py` классы и цвета Unfold. `templates/`, `static/`.

## Правила

- `static/unfold/` и `static/vendor/` не редактировать. В CSS Unfold есть только классы из его
  шаблонов: если класса нет, добавьте правило в `static/admin.css`.
- Без сборки фронтенда, CDN и inline-скриптов (CSP).
- HTML-атрибуты в шаблонах не склеивать строками, передавать словарём (`attrs={...}`).
- Каждый POST проверяет CSRF, каждый роут проверяет права.
- Записи выбирать только через `view.get_query(request)`.
- Вне `Database.run` не обращаться к ORM-объектам.
- Новые строки интерфейса: `t(...)` и перевод в `i18n.py`.
- Тест на каждую фичу; `.venv/bin/python -m pytest` и `.venv/bin/mypy alchemy_admin examples/shared.py`.
