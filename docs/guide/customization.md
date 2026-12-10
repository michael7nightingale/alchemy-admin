# Внешний вид и языки

```python
admin = Admin(
    engine,
    secret_key=SECRET,
    authenticate=check,
    title="Магазин",
    logo="/static/logo.svg",
    primary_color="#0ea5e9",
    environment=("Production", "red"),
    language="ru",
    translations={"Dashboard": "Сводка"},
    templates_dir="admin_templates",
    static_dir="admin_static",
    extra_css=("/admin/assets/custom.css",),
)
```

## Замена шаблонов

Файл в `templates_dir` с тем же именем заменяет встроенный. Чтобы дополнить, а не переписать:

```html
{% extends "alchemy_admin/dashboard.html" %}
{% block before %}<p>Объявление</p>{% endblock %}
```

Для одной модели: `list_template`, `form_template`.

## CSS и JS

Встроенный CSS взят из Unfold и содержит только классы из его шаблонов. Свои классы описывайте
в `extra_css`. Inline-скрипты запрещены политикой CSP, подключайте файлы через `extra_js`.
Если нужен внешний источник, передайте свою `content_security_policy`.

## Языки

`en` и `ru` встроены. Для другого языка передайте `language="de"` и словарь `translations`:
ключи это английские строки из `alchemy_admin/i18n.py`.
