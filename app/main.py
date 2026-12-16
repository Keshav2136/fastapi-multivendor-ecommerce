"""Multi-vendor e-commerce web app + API - FastAPI.

SQLite by default; set DATABASE_URL to a postgresql:// URL (e.g. a
Supabase pooler string) to use Postgres instead -- see app.db and the
README. Server-rendered storefront/dashboard/forms live in app.web;
the JSON API below shares the same database. Optional API-key/JWT
auth (off unless API_KEY or JWT_SECRET is set) lives in app.auth.

Vendors list products; customers place orders that can span vendors.
Order total is computed server-side from product prices; stock is
decremented atomically and overselling is rejected.
"""
import os
from datetime import datetime, timezone
from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

from app.auth import OptionalAuthMiddleware
from app.db import IntegrityError, connect

DB = os.getenv("SHOP_DB", "shop.db")  # legacy SQLite path default
app = FastAPI(title="Multi-Vendor Marketplace", version="1.2.0")
app.add_middleware(OptionalAuthMiddleware)

SCHEMA = """
CREATE TABLE IF NOT EXISTS vendors(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE, email TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS products(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vendor_id INTEGER NOT NULL REFERENCES vendors(id),
    name TEXT NOT NULL, price_cents INTEGER NOT NULL CHECK(price_cents>=0),
    stock INTEGER NOT NULL DEFAULT 0 CHECK(stock>=0));
CREATE TABLE IF NOT EXISTS orders(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    customer TEXT NOT NULL, total_cents INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'placed', created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS order_items(
    order_id INTEGER NOT NULL REFERENCES orders(id),
    product_id INTEGER NOT NULL, vendor_id INTEGER NOT NULL,
    qty INTEGER NOT NULL, price_cents INTEGER NOT NULL);
"""

def db():
    return connect("SHOP_DB", "shop.db", SCHEMA)

class VendorIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    email: str = Field(min_length=3, max_length=200)

class ProductIn(BaseModel):
    vendor_id: int
    name: str = Field(min_length=1, max_length=200)
    price_cents: int = Field(ge=0)
    stock: int = Field(default=0, ge=0)

class ItemIn(BaseModel):
    product_id: int
    qty: int = Field(ge=1, le=100)

class OrderIn(BaseModel):
    customer: str = Field(min_length=1, max_length=120)
    items: list[ItemIn] = Field(min_length=1)

@app.get("/healthz")
def healthz():
    with db() as c: c.execute("SELECT 1")
    return {"status": "ok"}

@app.post("/vendors", status_code=201)
def create_vendor(v: VendorIn):
    try:
        with db() as c:
            cur = c.execute("INSERT INTO vendors(name,email) VALUES(?,?)", (v.name.strip(), v.email.strip()))
            r = c.execute("SELECT * FROM vendors WHERE id=?", (cur.lastrowid,)).fetchone()
    except IntegrityError:
        raise HTTPException(409, "vendor name already exists")
    return dict(r)

@app.get("/vendors")
def list_vendors():
    with db() as c: return {"vendors": [dict(r) for r in c.execute("SELECT * FROM vendors ORDER BY id")]}

@app.post("/products", status_code=201)
def create_product(p: ProductIn):
    with db() as c:
        if not c.execute("SELECT 1 FROM vendors WHERE id=?", (p.vendor_id,)).fetchone():
            raise HTTPException(404, "vendor not found")
        cur = c.execute("INSERT INTO products(vendor_id,name,price_cents,stock) VALUES(?,?,?,?)",
                        (p.vendor_id, p.name.strip(), p.price_cents, p.stock))
        r = c.execute("SELECT * FROM products WHERE id=?", (cur.lastrowid,)).fetchone()
    return dict(r)

@app.get("/products")
def list_products(vendor_id: int | None = None, q: str | None = None,
                  limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)):
    sql, args = "SELECT * FROM products WHERE 1=1", []
    if vendor_id is not None: sql += " AND vendor_id=?"; args.append(vendor_id)
    if q: sql += " AND name LIKE ?"; args.append(f"%{q}%")
    sql += " ORDER BY id DESC LIMIT ? OFFSET ?"; args += [limit, offset]
    with db() as c: return {"products": [dict(r) for r in c.execute(sql, args)]}

@app.post("/orders", status_code=201)
def create_order(o: OrderIn):
    with db() as c:
        # Validate + price everything first, inside one transaction.
        lines, total = [], 0
        for it in o.items:
            p = c.execute("SELECT * FROM products WHERE id=?", (it.product_id,)).fetchone()
            if not p: raise HTTPException(404, f"product {it.product_id} not found")
            if p["stock"] < it.qty: raise HTTPException(409, f"insufficient stock for product {it.product_id}")
            total += p["price_cents"] * it.qty
            lines.append((p, it.qty))
        cur = c.execute("INSERT INTO orders(customer,total_cents,created_at) VALUES(?,?,?)",
                        (o.customer.strip(), total, datetime.now(timezone.utc).isoformat()))
        oid = cur.lastrowid
        for p, qty in lines:
            c.execute("UPDATE products SET stock=stock-? WHERE id=?", (qty, p["id"]))
            c.execute("INSERT INTO order_items VALUES(?,?,?,?,?)", (oid, p["id"], p["vendor_id"], qty, p["price_cents"]))
        items = [dict(r) for r in c.execute("SELECT * FROM order_items WHERE order_id=?", (oid,))]
    return {"id": oid, "customer": o.customer.strip(), "total_cents": total,
            "status": "placed", "items": items,
            "vendor_ids": sorted({i["vendor_id"] for i in items})}

@app.get("/orders/{order_id}")
def get_order(order_id: int):
    with db() as c:
        o = c.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
        if not o: raise HTTPException(404, "not found")
        items = [dict(r) for r in c.execute("SELECT * FROM order_items WHERE order_id=?", (order_id,))]
    return {**dict(o), "items": items}

@app.get("/vendors/{vendor_id}/sales")
def vendor_sales(vendor_id: int):
    with db() as c:
        if not c.execute("SELECT 1 FROM vendors WHERE id=?", (vendor_id,)).fetchone():
            raise HTTPException(404, "vendor not found")
        r = c.execute("""SELECT COALESCE(SUM(qty*price_cents),0) AS revenue_cents,
                         COALESCE(SUM(qty),0) AS units
                         FROM order_items WHERE vendor_id=?""", (vendor_id,)).fetchone()
    return {"vendor_id": vendor_id, **dict(r)}

# Server-rendered web UI (storefront + dashboard + HTML forms); API unchanged.
from app.web import create_web_router  # noqa: E402

app.include_router(create_web_router(db))
