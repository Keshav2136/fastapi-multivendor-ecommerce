# Multi-Vendor E-commerce API (FastAPI)

Python 3.12 / FastAPI marketplace backend with SQLite (stdlib, no ORM).
Vendors list products; one customer order can span multiple vendors.
Totals are computed server-side from stored prices (integer cents, never
floats), stock is decremented in the same transaction, overselling -> 409.

## Endpoints
- `GET /healthz`
- `POST /vendors` / `GET /vendors` / `GET /vendors/{id}/sales`
- `POST /products` / `GET /products?vendor_id=1&q=key`
- `POST /orders` `{"customer":"Keshav","items":[{"product_id":1,"qty":1}]}`
- `GET /orders/{id}`

## Run
```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8001
curl -X POST localhost:8001/vendors -H 'Content-Type: application/json' -d '{"name":"Alpha","email":"a@x.in"}'
```
Docs at http://127.0.0.1:8001/docs

## Test
```sh
.venv/bin/pip install -r requirements-dev.txt && .venv/bin/pytest -q
```

## Honest limits
Starter-grade: no auth/payments, single-file SQLite, no migrations or
order-status lifecycle yet. Next: vendor JWT auth, PostgreSQL, payments, CI.
