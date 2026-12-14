# MusicWebShop_FastAPI

FastAPI / SQLAlchemy / SQLite version of the MusicWebShop ASP.NET Core backend. The default
database is empty and is never dropped on startup.

## Quick start (Windows 10 + VS Code)

1. Install Python 3.13 (tick **Add python.exe to PATH**) and VS Code with the Microsoft Python extension.
2. Open `backend` folder in VS Code, then in the integrated PowerShell terminal:

```powershell
py -3.13 -m venv .venv
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
```

3. Edit `.env`. Set `JWT_SECRET` to a random value of at least 32 characters
   (`python -c "import secrets; print(secrets.token_urlsafe(48))"`). The API refuses to start with a
   missing or placeholder secret. Keep `.env` private.
4. Start the API: `python -m scripts.run_server` — the start-up banner prints the real URLs.
5. Create the first administrator (separate terminal): `python -m scripts.create_admin`

Tables are created automatically; existing data is never deleted.

## HTTPS — required for the existing Angular app

The Angular client in the original repository calls **`https://localhost:7025/api`**
(`frontend/src/app/constants.ts`). With the default HTTP setup it cannot reach this API.
Either enable HTTPS here (recommended), or change that constant to `http://localhost:7025/api`.

Create a certificate that is valid for `localhost`, e.g. with [mkcert](https://github.com/FiloSottile/mkcert):

```powershell
mkcert -install
New-Item -ItemType Directory certs
mkcert -cert-file certs\localhost.pem -key-file certs\localhost-key.pem localhost 127.0.0.1 ::1
```

Then set both values in `.env` and restart (`certs/`, `*.pem` and `*.key` are git-ignored):

```ini
SSL_CERTFILE=certs/localhost.pem
SSL_KEYFILE=certs/localhost-key.pem
```

Set both or neither; a missing file stops the start-up with a clear message. Do not use a
self-signed development certificate in production.

## API documentation (Swagger)

Open `/docs` (e.g. https://localhost:7025/docs). Endpoints are grouped into sections that start
collapsed. To try protected endpoints, call `POST /api/auth/login`, copy the `token`, click
**Authorize** and paste it.

| Section | Prefix | What it covers |
|---|---|---|
| System | `/`, `/health` | status and health check |
| Authentication | `/api/auth` | register, login |
| Items | `/api/items` | catalogue: list/filter/sort, detail, stock, create, update, delete |
| Users | `/api/users` | list, profile, update, delete, create employee |
| Carts | `/api/carts` | list, active cart, detail, create, delete |
| Cart items | `/api/carts/cartItems` | cart lines: add, change quantity, remove |
| Payments | `/api/payments` | Stripe checkout session, payment status, webhook |

Every endpoint lists the roles allowed to call it, its error responses and a typed response model.
`/redoc` shows the same documentation as a read-only reference.

## Stripe

Set `STRIPE_SECRET_KEY` and `STRIPE_WEBHOOK_SECRET` to **test-mode** values. Without them checkout and
webhook answer 503; no payment success is ever faked. The cart becomes `paid` only through the signed
webhook, and a `paid` cart is never changed again by late or repeated events. The success and cancel
URLs sent by the client must belong to an origin in `CORS_ORIGINS`.

Local webhook testing with the Stripe CLI (it prints the `whsec_...` value for `STRIPE_WEBHOOK_SECRET`):

```powershell
stripe listen --forward-to https://localhost:7025/api/payments/webhook
```

## Optional demo data

`python -m scripts.seed_demo` — refuses to run on a non-empty database. Demo accounts:
`customer@example.com`, `admin@example.com`, `employee@example.com` (password `DemoPass123!`).
Never use these on a shared deployment.

## Tests and code style

```powershell
pytest -q
```

Formatting/lint tools are optional developer tools (`pip install black ruff`, settings are in
`pyproject.toml`): `black .` and `ruff check .`

## Project layout

```text
app/
  main.py            application wiring, error handling, Swagger settings
  api/routes/        one module per resource (auth, items, users, carts, cart_items, payments)
  api/               shared helpers (deps, pagination, lookups, mappers, documented error responses)
  services/          stock handling and Stripe event processing
  core/ db/ models/ schemas/
scripts/             run_server, create_admin, seed_demo
tests/               unit, API, regression and documentation tests
```

## Notes

- Route prefixes, HTTP verbs, camelCase JSON, role names, the 30-minute JWT and the legacy login 404
  are unchanged from the .NET API. The internal Python package is still called `app`, and the
  database default is still `./data/musicwebshop.db`, so upgrades keep existing data.
- Limits: passwords up to 72 bytes (bcrypt), page size up to 100, quantity up to 9999, prices with at
  most two decimals. E-mail addresses are stored in lower case.
- Errors are RFC 9457 style problem details. `detail` is always text (the Angular client shows it);
  validation errors also carry a structured `errors` list.
- Alembic is a dependency for future schema changes; schema creation is currently non-destructive
  `create_all`. Introduce versioned migrations before changing the schema.
