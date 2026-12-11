# Как внести вклад

Спасибо, что помогаете. Подойдут исправления, тесты, документация и переводы.

## Окружение

Нужны Python 3.10+ и [uv](https://docs.astral.sh/uv/).

```bash
uv sync
```

```bash
uv run pre-commit install
```

## Перед pull request

```bash
uv run ruff check . && uv run ruff format --check . && uv run ty check && uv run pytest
```

Браузерные тесты берут установленный Chrome или Chromium (`uv run playwright install chromium`),
без них пропускаются. Тесты с серверами включаются переменными `ADMIN_TEST_POSTGRES`,
`ADMIN_TEST_MYSQL`, `ADMIN_TEST_REDIS` (базы и Redis очищаются).

## Требования к изменениям

- Исправление ошибки приходит с тестом, который без него падает.
- Новая возможность: тест, страница в `docs/guide/` и строка в `CHANGELOG.md`.
- JavaScript: сценарий в `tests/test_browser.py`.
- Строки интерфейса через `t(...)` с переводом в `alchemy_admin/i18n.py`.
- Без сборки фронтенда, CDN и inline-скриптов. `static/unfold/` и `static/vendor/` не редактируются.
- Каждый маршрут проверяет права, каждый POST проверяет CSRF, записи выбираются через `get_query`.

## Где что лежит

См. [docs/development.md](docs/development.md).

## Коммиты

Короткий заголовок в стиле [Conventional Commits](https://www.conventionalcommits.org/):
`feat:`, `fix:`, `docs:`, `refactor:`, `test:`.

Уязвимости не публикуйте в issues, см. [SECURITY.md](SECURITY.md).
