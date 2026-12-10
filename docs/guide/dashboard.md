# Дашборд, меню и страницы

## Дашборд

```python
def dashboard(session, request) -> dict:
    return {
        "stats": [("Выручка", "12 400 ₽"),
                  {"title": "План", "value": "64%", "progress": 64, "icon": "flag", "footer": "за месяц"}],
        "charts": [{"title": "Продажи", "type": "line", "labels": ["пн", "вт"],
                    "datasets": [{"label": "₽", "data": [10, 20]}]}],
        "tables": [{"title": "Топ", "headers": ["Товар", "Шт"], "rows": [["Лампа", 5]]}],
    }

admin = Admin(engine, secret_key=SECRET, authenticate=check, dashboard=dashboard)
```

Типы графиков: `bar`, `line`, `pie`, `doughnut`. Счётчики по моделям добавляются сами.

## Меню

- `category`, `icon`, `show_in_menu` у `ModelView`.
- `nav_badge(session, request)` выводит счётчик у пункта.
- `admin.add_link("Документация", "https://...", icon="menu_book")`.
- Поиск по Ctrl+K ищет по разделам и записям.

## Свои страницы

```python
async def report(request):
    return {"total": 42}          # контекст шаблона или готовый Response

admin.add_page("reports/sales", "Продажи", report, template="sales.html",
               permission=lambda request: True)
```

```html
{% extends "base.html" %}
{% block heading %}Продажи{% endblock %}
{% block content %}Всего: {{ total }}{% endblock %}
```

Формы на своих страницах должны передавать `<input type="hidden" name="csrf" value="{{ csrf }}">`.
