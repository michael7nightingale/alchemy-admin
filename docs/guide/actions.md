# Действия и хуки

```python
@action("Опубликовать", confirm="Опубликовать выбранные?", icon="publish")
def publish(self, session, objects, request) -> str:
    for post in objects:
        post.published = True
    return f"Опубликовано: {len(objects)}"
```

| `location` | Где кнопка | Сигнатура |
|---|---|---|
| `bulk` (по умолчанию) | панель под списком | `(self, session, objects, request)` |
| `row` | в строке списка | то же, список из одной записи |
| `detail` | на странице записи | то же |
| `toolbar` | над списком | `(self, session, request)` |

Можно несколько мест: `location=("bulk", "row")`. Параметры `danger`, `permission`
(какое право требуется, по умолчанию `edit`), `icon`.

## Действие с формой

```python
@action("Изменить цену", form=[ActionField("percent", "Процент", kind="number")])
def change_price(self, session, objects, request, data: dict) -> str: ...
```

`kind`: `text`, `textarea`, `number`, `date`, `boolean`, `select` (с `choices`).

Действие может вернуть строку (сообщение), `Response` (скачивание, переход) или `None`.

## Хуки

| Метод | Когда |
|---|---|
| `before_save(session, obj, data, created, request)` | до записи, можно менять `obj` |
| `after_save(session, obj, created, request)` | после flush, в той же транзакции |
| `before_delete(session, obj, request)` | перед удалением |
| `async after_commit(request, event, object_ids)` | после успешной транзакции |

Все, кроме `after_commit`, это обычные функции с sync `Session`, даже в async-приложении.
Письма, очереди и сброс кэша делайте в `after_commit`. `ValidationError` отменяет транзакцию.
