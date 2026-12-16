# Multi-Vendor Marketplace — Web App + API (FastAPI)

Python 3.12 / FastAPI marketplace, SQLite by default and
Postgres/Supabase via `DATABASE_URL` (no ORM; see below). Vendors
list products; one customer order can span multiple vendors. It is a full
web application **and** a JSON REST API over the same database:

- **Web UI** (`app/web.py`): server-rendered storefront/dashboard with
  stats cards (vendors / products / orders / revenue), add-vendor and
  list-product forms, a searchable catalog, an order form with a quantity
  box per product (one submit = one multi-vendor order), vendor sales
  table, recent orders, plus order-detail and vendor-detail pages.
  Plain HTML forms with inline CSS — no JavaScript, no external assets,
  no template engine. All user content is HTML-escaped.
- **JSON API** (`app/main.py`): unchanged REST endpoints.

Both paths enforce the same rules: totals are computed server-side from
stored prices (integer cents, never floats — form prices like `4999.00`
are converted with `Decimal`), stock is decremented in the same
transaction, and overselling is rejected (409).

## Web pages
- `GET /` — storefront/dashboard (supports `?q=key&vendor_id=1` filters)
- `POST /web/vendors` · `POST /web/products` · `POST /web/orders`
- `GET /web/orders/{id}` — order detail with per-vendor line items
- `GET /web/vendors/{id}` — vendor products, units sold and revenue

## JSON API
- `GET /healthz`
- `POST /vendors` / `GET /vendors` / `GET /vendors/{id}/sales`
- `POST /products` / `GET /products?vendor_id=1&q=key`
- `POST /orders` `{"customer":"Asha","items":[{"product_id":1,"qty":1}]}`
- `GET /orders/{id}`

## Run
```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8001
```
Open http://127.0.0.1:8001/ for the marketplace,
http://127.0.0.1:8001/docs for the API docs, or use the API directly:
```sh
curl -X POST localhost:8001/vendors -H 'Content-Type: application/json' -d '{"name":"Alpha","email":"a@example.com"}'
```
SQLite path via `SHOP_DB` env var (default `shop.db`), or set
`DATABASE_URL` for Postgres/Supabase (below).

## Test
```sh
.venv/bin/pip install -r requirements-dev.txt && .venv/bin/pytest -q
```
12 tests: multi-vendor JSON order flow, storefront + vendor/product/
order forms, oversell rejection, validation, escaping, plus
`DATABASE_URL` parsing, SQLite-to-Postgres SQL translation and the
optional auth gate. Tests are pinned to temp SQLite with auth off
(`tests/conftest.py`), so they pass with no Postgres server even if
`DATABASE_URL` is set in your shell -- and never touch that database.

## Postgres / Supabase (optional)

SQLite is the default and needs no server. Set `DATABASE_URL` to a
`postgresql://` URL to use Postgres instead (the `psycopg` driver in
`requirements.txt` is only imported then; see `.env.example`).
Tables are created automatically (`CREATE TABLE IF NOT EXISTS`) on
first use; there is no migration tool, so schema changes are manual.

Local Postgres via Docker (database only; the app runs on the host):
```sh
docker compose up -d db
DATABASE_URL=postgresql://app:devpassword@localhost:5434/marketplace .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8001
```

Supabase: create a project, open **Connect** in the dashboard, copy
the **Transaction pooler** connection string, and use it as
`DATABASE_URL` (URL-encode the password if it has special characters):
```sh
DATABASE_URL='postgresql://postgres.<project-ref>:<password>@aws-<region>.pooler.supabase.com:6543/postgres?sslmode=require' .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8001
```
Use the pooler (port 6543, transaction mode) rather than the direct
connection (port 5432, which needs IPv6 or a paid IPv4 add-on on many
networks); the session pooler on 5432 also works. The adapter disables psycopg prepared statements
(`prepare_threshold=None`), which transaction pooling
requires.
`DATABASE_URL` is a server-side secret: never ship it to a browser.
This app connects directly to Postgres as the table owner, so
Supabase Row Level Security does not protect these tables and the
anon/service API keys are not used -- keep the URL private.

## Optional auth (API key / JWT)

Off by default. Set `API_KEY` and/or `JWT_SECRET` to require auth on
everything except `GET /healthz`:
```sh
API_KEY=<choose-a-long-random-string> .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8001
curl -H 'X-API-Key: <key>' localhost:<port>/...
```
Browsers get a login form at `/auth/login` (paste the key/JWT; sets
an HttpOnly cookie). With `JWT_SECRET` set, `Authorization: Bearer
<jwt>` is accepted when the HS256 signature and `exp`/`nbf` check
out; optionally pin `JWT_AUDIENCE` / `JWT_ISSUER`. That covers
Supabase Auth tokens signed with the legacy JWT secret (audience
`authenticated`, issuer `https://<project-ref>.supabase.co/auth/v1`);
asymmetric signing keys (RS256/ES256) are not supported. This is a
starter-grade shared-key gate, not user accounts: no sign-up,
per-user identity or revocation. Serve over HTTPS in deployment.

## Honest limits
Starter-grade: optional shared-key/JWT gate only (no vendor
accounts), no payments, no CSRF tokens on the HTML forms, no
migrations or order-status lifecycle yet. Next: vendor auth,
payments, CI.
