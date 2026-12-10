# alchemy-admin: контекст для агента

Админка для SQLAlchemy 2.x (sync/async) на FastAPI и Litestar, интерфейс django-unfold. См. README.md.

Устройство, проверки и тесты: docs/development.md. Правила участия: CONTRIBUTING.md.
При изменении поведения обновляй docs/ и CHANGELOG.md. План задач: docs/roadmap.md.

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
