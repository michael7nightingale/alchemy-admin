# Фильтры

Достаточно перечислить поля, тип фильтра подберётся сам:

```python
list_filter = [Product.status, Product.category, Product.price, Product.created_at]
```

| Колонка | Класс | Поведение |
|---|---|---|
| enum, `choices` | `ChoiceFilter` | несколько значений |
| bool | `BooleanFilter` | да / нет |
| связь | `RelationFilter` | несколько записей, поиск на сервере |
| число, время | `RangeFilter` | от и до, включительно |
| дата, datetime | `DateRangeFilter` | сегодня, 7 и 30 дней, год, свой период |
| строка | `TextFilter` | содержит |

Вручную подключаются `RadioFilter` (одно значение) и `EmptyFilter` (пусто / заполнено):

```python
list_filter = [
    RadioFilter(Product.status),
    EmptyFilter(Product.image, "Картинка"),
    RangeFilter(Product.rating, "Оценка"),
]
```

Активные фильтры видны метками над списком, каждую можно снять. Фильтры работают и в экспорте.

## Свой фильтр

```python
class PriceClass(Filter):
    def apply_values(self, view, stmt, values):
        limits = {"cheap": 100, "mid": 1000}
        return stmt.where(Product.price <= max(limits[v] for v in values if v in limits))


list_filter = [PriceClass("price_class", "Ценовой класс", [("cheap", "Дешёвые"), ("mid", "Средние")])]
```

Значения приходят из адресной строки, поэтому проверяйте их и никогда не подставляйте в SQL строкой.
