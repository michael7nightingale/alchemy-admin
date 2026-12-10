# Список

Везде, где ждётся поле, можно писать `Product.name` или `"name"`.

```python
class ProductView(ModelView[Product]):
    name = "Товар"
    name_plural = "Товары"
    category = "Магазин"          # группа в меню
    icon = "inventory_2"          # Material Symbols

    list_display = [Product.name, Product.category, Product.price]
    search_fields = [Product.name, related(Product.category, Category.name)]
    ordering = [Product.created_at.desc()]
    per_page = 50
```

## Оформление колонок

```python
list_display = [
    ListColumn(Product.name, subtitle=Product.sku),
    ListColumn(Product.price, style="money", suffix=" ₽"),
    ListColumn(Product.rating, style="progress", max_value=5),
    ListColumn(Product.margin, format="{:.1%}", align="right", label="Маржа"),
]
```

| `style` | Как выглядит |
|---|---|
| `money`, `number` | разделители разрядов, по правому краю |
| `progress` | полоска от 0 до `max_value` |
| `image` | миниатюра (поля из `file_fields` и так показываются картинкой) |
| `link`, `email` | ссылка |
| `code` | моноширинный текст |
| `color` | квадратик цвета |

!!! note
    Колонка из `list_editable` выводится полем ввода: `style` и `format` к ней не применяются.

## Вычисляемые колонки

```python
@display("Остаток", badge={"есть": "green", "нет": "red"})
def stock(self, obj: Product) -> str:
    return "есть" if obj.in_stock else "нет"

list_display = [Product.name, stock]
```

`@display(boolean=True)` показывает значок да/нет. Цвета значений для обычных полей задаёт
`badges = {Product.status: {Status.ACTIVE: "green"}}`.

## Вкладки, правка, раскрытие, порядок

```python
list_tabs = [("Все", None), ("Активные", lambda q: q.where(Product.status == Status.ACTIVE))]
list_editable = [Product.price, Product.in_stock]
list_details = [Product.description]
ordering_field = Product.position       # строки перетаскиваются мышью
```

Перетаскивание работает, когда не включены поиск, фильтры, вкладки и сортировка по колонке.

## Связи и скорость

По умолчанию связи в списке догружаются отдельными запросами по мере надобности. Для больших
списков загрузите их заранее:

```python
def get_query(self, request):
    return select(Product).options(selectinload(Product.category), selectinload(Product.tags))
```
