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
    login_url = "https://sso.example.com/login"  # None: встроенная форма

    async def current_user(self, request):
        return await user_from_cookie(request)  # None означает «не вошёл»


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

Этот запрос применяется к списку, формам, действиям, поиску, экспорту, истории, выбору связей
и к тому, как эта модель видна из других: недоступная связанная запись не показывается и не
теряется при сохранении.

## Выход пользователя и отзыв сессий

```python
admin = Admin(engine, secret_key=SECRET, authenticate=check,
              load_user=find_active_user,                 # None: сессия закончилась
              session_store=RedisSessionStore(redis))     # или MemorySessionStore()

await admin.revoke("user@example.com")                    # выйти на всех устройствах
```

`load_user` проверяется на каждом запросе. `revoke` требует `session_store`.

## Лимит попыток входа

Считается по паре «адрес и логин», отдельно действует лимит на адрес (в 10 раз выше).
При нескольких воркерах передайте `rate_limiter=RedisRateLimiter(redis)`.

За обратным прокси включите proxy headers (`uvicorn --proxy-headers --forwarded-allow-ips=...`),
иначе все пользователи будут с адреса прокси.
