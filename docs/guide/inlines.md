# Inline-формы

Строки one-to-many редактируются прямо в форме родителя.

```python
class VariantInline(Inline[Variant]):
    relation = Product.variants
    stacked = False                      # True: блок на каждую строку вместо таблицы
    form_fields = [Variant.size, Variant.stock]
    fields_config = [FormField(Variant.stock, min=0, suffix="шт")]


class ProductView(ModelView[Product]):
    inlines = [VariantInline]
```

`Inline` это тот же `ModelView`: работают `fields_config`, виджеты, `file_fields`, хуки,
`get_query`, `can_create`, `can_edit`, `can_delete`.

- Пустая новая строка игнорируется.
- `ordering_field` задаёт порядок строк.
- Чтобы удаление родителя удаляло строки, объявите `cascade="all, delete-orphan"` в модели.

Вложенные inline и редактирование association object внутри many-to-many не поддерживаются:
для связующей модели используйте обычный inline.
