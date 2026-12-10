# Формы

## Макет

```python
layout = [
    Tab(
        "Основное",
        [
            Section("Главное", [(Product.name, Product.sku), Product.description]),
            Section("SEO", [Product.slug], collapsible=True, collapsed=True, description="Необязательно"),
        ],
    ),
    Tab("Цены", [Section(fields=[(Product.price, Product.discount)])]),
]
```

- Кортеж ставит поля в один ряд.
- Без вкладок передавайте в `layout` сразу секции или поля.
- Если макет не нужен, хватит `form_fields = [...]`, `exclude`, `readonly_fields`.

## Настройка полей

```python
fields_config = [
    FormField(Product.price, suffix="₽", help_text="С НДС", min=0),
    FormField(Product.sku, placeholder="AB-123", validators=[regex(r"[A-Z]{2}-\d+")]),
    FormField(Product.slug, slug_from=Product.name),
    FormField(Product.keywords, widget="tags"),
    FormField(Product.discount, show_if=(Product.status, Status.ACTIVE)),
]
```

| Параметр | Назначение |
|---|---|
| `label`, `help_text`, `placeholder` | тексты |
| `prefix`, `suffix` | приставки рядом с полем |
| `readonly`, `required`, `default` | поведение |
| `choices` | свой список значений для обычной колонки |
| `validators` | `min_value`, `max_value`, `min_length`, `regex`, `email` или своя функция с `ValueError` |
| `show_if` | `(другое поле, значение или значения)` |
| `slug_from` | автозаполнение при создании |
| `widget`, `min`, `max`, `step` | вид поля |

`widget`: `textarea`, `radio`, `checkboxes` (many-to-many), `color`, `email`, `url`, `tel`,
`slider`, `tags` (JSON, ARRAY или строка), `richtext` (HTML очищается на сервере).

## Типы колонок из коробки

Строки, текст, числа, `Decimal`, bool, даты и время, `Interval`, enum, JSON, UUID, ARRAY,
many-to-one и many-to-many. `LargeBinary` показывается только для чтения.

## Пароли

```python
password_fields = {User.password_hash: hash_password}
```

Поле всегда пустое. Пустое значение при редактировании оставляет старый пароль.

## Свой виджет

```python
class Money(Widget):
    input_type = "text"
    template = None  # или имя шаблона из templates_dir

    def parse(self, raw: str) -> int | None:
        return round(float(raw) * 100) if raw else None

    def format(self, value) -> str:
        return "" if value is None else f"{value / 100:.2f}"


widgets = {Product.price_cents: Money()}
```

`register_type(MyType, widget)` назначает виджет всем колонкам своего SQLAlchemy-типа.

## Проверка между полями

```python
def before_save(self, session, obj: Product, data: dict, created: bool, request) -> None:
    if obj.discount and obj.discount >= obj.price:
        raise ValidationError({"discount": "Скидка больше цены"})
```

## Одновременное редактирование

Сохраняются только поля, которые изменил сам пользователь, поэтому правки других людей в остальных
полях не затираются. Если двое изменили одно и то же поле, второй увидит ошибку с текущим
значением. Повторное сохранение перезапишет его осознанно.

Пароли и файлы так не сравниваются: сохраняется то, что отправлено последним.
