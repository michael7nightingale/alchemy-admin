# Права и авторизация

`Admin` не создаётся без явного выбора: `authenticate`, `auth_backend` или `allow_anonymous=True`.

## Проверка пароля

```python
async def check(username: str, password: str) -> str | bool:
    user = await find_user(username)
    return user.email if user and verify(password, user.password_hash) else False

admin = Admin(engine, secret_key=SECRET, authenticate=check, https_only=True)
```

## Свой backend и SSO

```python
class CookieAuth(AuthBackend):
    login_url = "https://sso.example.com/login"     # None: встроенная форма

    async def current_user(self, request):
        return await user_from_cookie(request)      # None означает «не вошёл»

admin = Admin(engine, secret_key=SECRET, auth_backend=CookieAuth())
```

Результат `current_user` доступен как `request.state.admin_user`.

## Роли

```python
def has_permission(self, request, permission) -> bool:
    user = request.state.admin_user
    if permission == "delete":
        return user.is_superuser
    return super().has_permission(request, permission)
```

Права: `view`, `create`, `edit`, `delete`, `export`, `import`.

## Доступ к строкам

```python
def get_query(self, request):
    return select(Order).where(Order.shop_id == request.state.admin_user.shop_id)
```

Этот запрос применяется к списку, формам, действиям, поиску, экспорту, истории и выбору связей
этой модели. Подписи уже связанных записей в чужих списках показываются без этой проверки.
