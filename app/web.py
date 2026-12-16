"""Server-rendered web UI for the multi-vendor marketplace.

Plain HTML forms + inline CSS only: no JavaScript, no external assets,
no template engine. The JSON API in ``app.main`` is unchanged; these
routes share the same database (SQLite by default, Postgres via
``DATABASE_URL``) through the ``db`` callable passed to
:func:`create_web_router`.

The order form lists every product with a quantity box, so one submit
can place a single order spanning several vendors — the same rule the
API enforces: totals are computed server-side from stored prices
(integer cents) and stock is decremented in the same transaction.
"""
import html
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.db import IntegrityError

CSS = """
*{box-sizing:border-box}body{margin:0;font-family:system-ui,-apple-system,'Segoe UI',sans-serif;
background:#faf6f0;color:#2b2118}header{background:#7a3b12;color:#fff;padding:1.2rem 1rem}
.wrap{max-width:960px;margin:0 auto;padding:0 1rem}header h1{margin:0;font-size:1.5rem}
header p{margin:.25rem 0 0;opacity:.88}main{padding:1.25rem 0 3rem}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:.75rem;margin-bottom:1rem}
.card{background:#fff;border:1px solid #ecdfd2;border-radius:10px;padding:1rem}
.card b{display:block;font-size:1.5rem}.card span{color:#7a6a5c;font-size:.85rem}
section{background:#fff;border:1px solid #ecdfd2;border-radius:10px;padding:1rem;margin-bottom:1rem}
h2{margin:.1rem 0 .8rem;font-size:1.05rem}form.row{display:flex;gap:.5rem;flex-wrap:wrap;align-items:end}
label{display:flex;flex-direction:column;gap:.25rem;font-size:.85rem;color:#7a6a5c}
label.grow{flex:1;min-width:180px}input,select{padding:.55rem .6rem;border:1px solid #d8c6b4;
border-radius:8px;font:inherit;background:#fff;color:#2b2118}
input.qty{width:5.5rem}button,.btn{padding:.55rem 1rem;border:0;border-radius:8px;background:#7a3b12;
color:#fff;font:inherit;cursor:pointer;text-decoration:none;display:inline-block}
button.secondary,.btn.secondary{background:#f3e8db;color:#7a3b12}
table{width:100%;border-collapse:collapse}
th,td{text-align:left;padding:.55rem .4rem;border-bottom:1px solid #f3ece3;vertical-align:middle}
th{color:#7a6a5c;font-size:.8rem;text-transform:uppercase;letter-spacing:.04em}
td.num,th.num{text-align:right}.out{color:#a11;font-weight:600}
.error{background:#fdecec;border:1px solid #f3b8b8;color:#8a1414;border-radius:10px;padding:.8rem 1rem;margin-bottom:1rem}
.empty{color:#7a6a5c;padding:1rem 0}footer{color:#7a6a5c;font-size:.85rem;padding-bottom:2rem}
a{color:#7a3b12}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:1rem}
.grid section{margin-bottom:0}
"""


def esc(value) -> str:
    return html.escape(str(value), quote=True)


def money(cents: int) -> str:
    return f"{cents / 100:,.2f}"


def parse_price(raw: str) -> int | None:
    """Decimal string -> integer cents, or None if not a valid price."""
    try:
        value = Decimal(raw.strip())
    except (InvalidOperation, AttributeError):
        return None
    if value < 0 or -value.as_tuple().exponent > 2:
        return None
    return int(value * 100)


def page(title: str, body: str) -> HTMLResponse:
    doc = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)} · Marketplace</title><style>{CSS}</style></head>
<body><header><div class="wrap"><h1>Marketplace</h1>
<p>Multi-vendor storefront &amp; dashboard · JSON API at
<a style="color:#ffd9b3" href="/docs">/docs</a></p></div></header>
<main class="wrap">{body}</main>
<footer class="wrap">FastAPI + SQLite/Postgres · prices in integer cents · HTML forms, no JavaScript</footer>
</body></html>"""
    return HTMLResponse(doc)


def error_page(message: str, status: int = 400) -> HTMLResponse:
    body = (f'<div class="error">{esc(message)}</div>'
            '<p><a class="btn secondary" href="/">Back to marketplace</a></p>')
    resp = page("Error", body)
    resp.status_code = status
    return resp


def create_web_router(db) -> APIRouter:
    router = APIRouter(tags=["web"])

    @router.get("/", response_class=HTMLResponse)
    def dashboard(q: str = "", vendor_id: str = ""):
        with db() as c:
            stats = c.execute(
                """SELECT (SELECT COUNT(*) FROM vendors) vendors,
                          (SELECT COUNT(*) FROM products) products,
                          (SELECT COUNT(*) FROM orders) orders,
                          (SELECT COALESCE(SUM(total_cents),0) FROM orders) revenue"""
            ).fetchone()
            vendors = c.execute(
                """SELECT v.*, COALESCE(SUM(oi.qty*oi.price_cents),0) revenue_cents,
                          COALESCE(SUM(oi.qty),0) units
                   FROM vendors v LEFT JOIN order_items oi ON oi.vendor_id=v.id
                   GROUP BY v.id ORDER BY v.id"""
            ).fetchall()
            sql = ("""SELECT p.*, v.name vendor_name FROM products p
                      JOIN vendors v ON v.id=p.vendor_id WHERE 1=1""")
            args = []
            if vendor_id.isdigit():
                sql += " AND p.vendor_id=?"
                args.append(int(vendor_id))
            if q.strip():
                sql += " AND p.name LIKE ?"
                args.append(f"%{q.strip()}%")
            products = c.execute(sql + " ORDER BY p.id DESC LIMIT 200", args).fetchall()
            all_products = c.execute(
                """SELECT p.*, v.name vendor_name FROM products p
                   JOIN vendors v ON v.id=p.vendor_id ORDER BY v.name, p.name"""
            ).fetchall()
            orders = c.execute(
                "SELECT * FROM orders ORDER BY id DESC LIMIT 10").fetchall()

        cards = f"""<div class="cards">
          <div class="card"><b>{stats['vendors']}</b><span>vendors</span></div>
          <div class="card"><b>{stats['products']}</b><span>products</span></div>
          <div class="card"><b>{stats['orders']}</b><span>orders</span></div>
          <div class="card"><b>{money(stats['revenue'])}</b><span>total revenue</span></div>
        </div>"""

        vendor_form = """<section><h2>Add a vendor</h2>
        <form class="row" method="post" action="/web/vendors">
          <label class="grow">Name<input name="name" required maxlength="120"
            placeholder="Alpha Store"></label>
          <label class="grow">Email<input name="email" type="email" required
            maxlength="200" placeholder="store@example.com"></label>
          <button type="submit">Add vendor</button>
        </form></section>"""

        if vendors:
            options = "".join(
                f'<option value="{v["id"]}">{esc(v["name"])}</option>' for v in vendors)
            product_form = f"""<section><h2>List a product</h2>
            <form class="row" method="post" action="/web/products">
              <label>Vendor<select name="vendor_id">{options}</select></label>
              <label class="grow">Product<input name="name" required maxlength="200"
                placeholder="Keyboard"></label>
              <label>Price<input name="price" required inputmode="decimal"
                placeholder="4999.00"></label>
              <label>Stock<input name="stock" type="number" min="0" value="1"></label>
              <button type="submit">Add product</button>
            </form></section>"""
        else:
            product_form = ('<section><h2>List a product</h2>'
                            '<p class="empty">Add a vendor first.</p></section>')

        vendor_options = '<option value="">all vendors</option>' + "".join(
            f'<option value="{v["id"]}"{" selected" if vendor_id == str(v["id"]) else ""}>'
            f'{esc(v["name"])}</option>' for v in vendors)
        catalog = f"""<section><h2>Catalog</h2>
        <form class="row" method="get" action="/">
          <label class="grow">Search<input name="q" value="{esc(q)}"
            placeholder="product name contains…"></label>
          <label>Vendor<select name="vendor_id">{vendor_options}</select></label>
          <button type="submit">Filter</button>
          <a class="btn secondary" href="/">Clear</a>
        </form>"""
        if products:
            trs = "".join(
                f"""<tr><td>{esc(p['name'])}</td>
                <td><a href="/web/vendors/{p['vendor_id']}">{esc(p['vendor_name'])}</a></td>
                <td class="num">{money(p['price_cents'])}</td>
                <td class="num">{'<span class="out">out of stock</span>' if p['stock'] == 0 else p['stock']}</td></tr>"""
                for p in products)
            catalog += ("<table><thead><tr><th>Product</th><th>Vendor</th>"
                        "<th class='num'>Price</th><th class='num'>Stock</th></tr></thead>"
                        f"<tbody>{trs}</tbody></table></section>")
        else:
            catalog += '<p class="empty">No products match.</p></section>'

        if all_products:
            trs = "".join(
                f"""<tr><td>{esc(p['name'])}</td><td>{esc(p['vendor_name'])}</td>
                <td class="num">{money(p['price_cents'])}</td>
                <td class="num">{p['stock']} in stock</td>
                <td><input class="qty" type="number" name="qty_{p['id']}"
                           min="0" max="100" value="0" aria-label="Quantity for {esc(p['name'])}"></td></tr>"""
                for p in all_products)
            order_form = f"""<section><h2>Place an order</h2>
            <p>Set a quantity on any products — one order can span vendors.
               Total and stock are checked server-side.</p>
            <form method="post" action="/web/orders">
              <table><thead><tr><th>Product</th><th>Vendor</th>
              <th class="num">Price</th><th class="num">Stock</th><th>Qty</th></tr></thead>
              <tbody>{trs}</tbody></table>
              <p><label>Customer name
                <input name="customer" required maxlength="120" placeholder="Your name"></label></p>
              <button type="submit">Place order</button>
            </form></section>"""
        else:
            order_form = ('<section><h2>Place an order</h2>'
                          '<p class="empty">No products listed yet.</p></section>')

        if vendors:
            trs = "".join(
                f"""<tr><td><a href="/web/vendors/{v['id']}">{esc(v['name'])}</a></td>
                <td>{esc(v['email'])}</td><td class="num">{v['units']}</td>
                <td class="num">{money(v['revenue_cents'])}</td></tr>""" for v in vendors)
            vendor_table = ("<section><h2>Vendors &amp; sales</h2><table><thead><tr>"
                            "<th>Vendor</th><th>Email</th><th class='num'>Units sold</th>"
                            "<th class='num'>Revenue</th></tr></thead>"
                            f"<tbody>{trs}</tbody></table></section>")
        else:
            vendor_table = ('<section><h2>Vendors &amp; sales</h2>'
                            '<p class="empty">No vendors yet.</p></section>')

        if orders:
            trs = "".join(
                f"""<tr><td><a href="/web/orders/{o['id']}">#{o['id']}</a></td>
                <td>{esc(o['customer'])}</td><td>{esc(o['status'])}</td>
                <td>{esc(o['created_at'][:10])}</td>
                <td class="num">{money(o['total_cents'])}</td></tr>""" for o in orders)
            order_table = ("<section><h2>Recent orders</h2><table><thead><tr>"
                           "<th>Order</th><th>Customer</th><th>Status</th><th>Date</th>"
                           "<th class='num'>Total</th></tr></thead>"
                           f"<tbody>{trs}</tbody></table></section>")
        else:
            order_table = ('<section><h2>Recent orders</h2>'
                           '<p class="empty">No orders yet.</p></section>')

        body = (cards + f'<div class="grid">{vendor_form}{product_form}</div><br>'
                + catalog + order_form + vendor_table + order_table)
        return page("Marketplace", body)

    @router.post("/web/vendors")
    def create_vendor_from_form(name: str = Form(...), email: str = Form(...)):
        name, email = name.strip(), email.strip()
        if not name or len(name) > 120 or len(email) < 3 or len(email) > 200:
            return error_page("Vendor name and a valid email are required.")
        try:
            with db() as c:
                c.execute("INSERT INTO vendors(name,email) VALUES(?,?)", (name, email))
        except IntegrityError:
            return error_page("A vendor with that name already exists.", 409)
        return RedirectResponse("/", status_code=303)

    @router.post("/web/products")
    def create_product_from_form(vendor_id: int = Form(...), name: str = Form(...),
                                 price: str = Form(...), stock: int = Form(0)):
        name = name.strip()
        cents = parse_price(price)
        if not name or len(name) > 200:
            return error_page("Product name is required (max 200 characters).")
        if cents is None:
            return error_page("Price must be a non-negative amount with at most 2 decimals.")
        if stock < 0:
            return error_page("Stock cannot be negative.")
        with db() as c:
            if not c.execute("SELECT 1 FROM vendors WHERE id=?", (vendor_id,)).fetchone():
                return error_page("Vendor not found.", 404)
            c.execute(
                "INSERT INTO products(vendor_id,name,price_cents,stock) VALUES(?,?,?,?)",
                (vendor_id, name, cents, stock),
            )
        return RedirectResponse("/", status_code=303)

    @router.post("/web/orders")
    async def create_order_from_form(request: Request):
        form = await request.form()
        customer = str(form.get("customer", "")).strip()
        if not customer or len(customer) > 120:
            return error_page("Customer name is required.")
        wanted = []
        for key, value in form.items():
            if not key.startswith("qty_"):
                continue
            try:
                qty = int(str(value))
                product_id = int(key[4:])
            except ValueError:
                return error_page("Quantities must be whole numbers.")
            if qty < 0 or qty > 100:
                return error_page("Quantity per product must be between 0 and 100.")
            if qty:
                wanted.append((product_id, qty))
        if not wanted:
            return error_page("Pick at least one product (quantity above 0).")
        with db() as c:
            lines, total = [], 0
            for product_id, qty in wanted:
                p = c.execute("SELECT * FROM products WHERE id=?",
                              (product_id,)).fetchone()
                if not p:
                    return error_page(f"Product {product_id} not found.", 404)
                if p["stock"] < qty:
                    return error_page(
                        f"Insufficient stock for {p['name']} "
                        f"({p['stock']} left, {qty} requested).", 409)
                total += p["price_cents"] * qty
                lines.append((p, qty))
            cur = c.execute(
                "INSERT INTO orders(customer,total_cents,created_at) VALUES(?,?,?)",
                (customer, total, datetime.now(timezone.utc).isoformat()),
            )
            oid = cur.lastrowid
            for p, qty in lines:
                c.execute("UPDATE products SET stock=stock-? WHERE id=?", (qty, p["id"]))
                c.execute("INSERT INTO order_items VALUES(?,?,?,?,?)",
                          (oid, p["id"], p["vendor_id"], qty, p["price_cents"]))
        return RedirectResponse(f"/web/orders/{oid}", status_code=303)

    @router.get("/web/orders/{order_id}", response_class=HTMLResponse)
    def order_detail(order_id: int):
        with db() as c:
            o = c.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
            if not o:
                return error_page("Order not found.", 404)
            items = c.execute(
                """SELECT oi.*, p.name product_name, v.name vendor_name
                   FROM order_items oi
                   LEFT JOIN products p ON p.id=oi.product_id
                   LEFT JOIN vendors v ON v.id=oi.vendor_id
                   WHERE oi.order_id=?""", (order_id,),
            ).fetchall()
        trs = "".join(
            f"""<tr><td>{esc(i['product_name'] or i['product_id'])}</td>
            <td>{esc(i['vendor_name'] or i['vendor_id'])}</td>
            <td class="num">{i['qty']}</td><td class="num">{money(i['price_cents'])}</td>
            <td class="num">{money(i['qty'] * i['price_cents'])}</td></tr>"""
            for i in items)
        body = f"""<section><h2>Order #{o['id']} · {esc(o['status'])}</h2>
        <p>Customer: <b>{esc(o['customer'])}</b> · {esc(o['created_at'][:10])}</p>
        <table><thead><tr><th>Product</th><th>Vendor</th><th class="num">Qty</th>
        <th class="num">Unit price</th><th class="num">Line total</th></tr></thead>
        <tbody>{trs}</tbody></table>
        <p><b>Total: {money(o['total_cents'])}</b></p>
        <p><a class="btn secondary" href="/">Back to marketplace</a></p></section>"""
        return page(f"Order #{o['id']}", body)

    @router.get("/web/vendors/{vendor_id}", response_class=HTMLResponse)
    def vendor_detail(vendor_id: int):
        with db() as c:
            v = c.execute("SELECT * FROM vendors WHERE id=?", (vendor_id,)).fetchone()
            if not v:
                return error_page("Vendor not found.", 404)
            products = c.execute(
                "SELECT * FROM products WHERE vendor_id=? ORDER BY id DESC",
                (vendor_id,)).fetchall()
            sales = c.execute(
                """SELECT COALESCE(SUM(qty*price_cents),0) revenue_cents,
                          COALESCE(SUM(qty),0) units
                   FROM order_items WHERE vendor_id=?""", (vendor_id,),
            ).fetchone()
        cards = f"""<div class="cards">
          <div class="card"><b>{len(products)}</b><span>products listed</span></div>
          <div class="card"><b>{sales['units']}</b><span>units sold</span></div>
          <div class="card"><b>{money(sales['revenue_cents'])}</b><span>revenue</span></div>
        </div>"""
        if products:
            trs = "".join(
                f"""<tr><td>{esc(p['name'])}</td><td class="num">{money(p['price_cents'])}</td>
                <td class="num">{p['stock']}</td></tr>""" for p in products)
            listing = ("<section><h2>Products</h2><table><thead><tr><th>Product</th>"
                       "<th class='num'>Price</th><th class='num'>Stock</th></tr></thead>"
                       f"<tbody>{trs}</tbody></table></section>")
        else:
            listing = ('<section><h2>Products</h2>'
                       '<p class="empty">This vendor has no products yet.</p></section>')
        body = (f"<section><h2>{esc(v['name'])}</h2><p>{esc(v['email'])}</p></section>"
                + cards + listing
                + '<p><a class="btn secondary" href="/">Back to marketplace</a></p>')
        return page(v["name"], body)

    return router
