import os, tempfile, uuid
os.environ.setdefault("SHOP_DB", tempfile.mktemp(suffix=".db"))
from fastapi.testclient import TestClient
from app.main import app
c = TestClient(app)


def test_storefront_and_form_flow():
    suffix = uuid.uuid4().hex[:8]
    r = c.get("/")
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]
    for action in ('action="/web/vendors"', 'action="/web/products"'):
        assert action in r.text

    # two vendors via forms
    for name in (f"WebAlpha-{suffix}", f"WebBeta-{suffix}"):
        r = c.post("/web/vendors",
                   data={"name": name, "email": f"{name.lower()}@example.com"},
                   follow_redirects=False)
        assert r.status_code == 303
    vendors = {v["name"]: v["id"] for v in c.get("/vendors").json()["vendors"]}
    v1, v2 = vendors[f"WebAlpha-{suffix}"], vendors[f"WebBeta-{suffix}"]
    assert f"WebAlpha-{suffix}" in c.get("/").text

    # duplicate vendor name rejected
    assert c.post("/web/vendors",
                  data={"name": f"WebAlpha-{suffix}", "email": "x@example.com"}
                  ).status_code == 409

    # products via forms; decimal price stored as integer cents
    r = c.post("/web/products",
               data={"vendor_id": v1, "name": f"Keyboard-{suffix}",
                     "price": "4999.00", "stock": 5},
               follow_redirects=False)
    assert r.status_code == 303
    c.post("/web/products",
           data={"vendor_id": v2, "name": f"Mouse-{suffix}",
                 "price": "1499.50", "stock": 2},
           follow_redirects=False)
    products = {p["name"]: p for p in c.get("/products", params={"q": suffix}).json()["products"]}
    p1, p2 = products[f"Keyboard-{suffix}"], products[f"Mouse-{suffix}"]
    assert p1["price_cents"] == 499900 and p2["price_cents"] == 149950

    # catalog search + vendor page
    assert f"Keyboard-{suffix}" in c.get("/", params={"q": "Keyboard"}).text
    assert f"Mouse-{suffix}" in c.get(f"/web/vendors/{v2}").text

    # one order form spanning both vendors
    r = c.post("/web/orders",
               data={"customer": "Web Customer",
                     f"qty_{p1['id']}": "1", f"qty_{p2['id']}": "2"},
               follow_redirects=False)
    assert r.status_code == 303
    order_url = r.headers["location"]
    assert order_url.startswith("/web/orders/")
    detail = c.get(order_url)
    assert detail.status_code == 200
    assert "Web Customer" in detail.text and "7,998.00" in detail.text
    oid = int(order_url.rsplit("/", 1)[1])
    assert c.get(f"/orders/{oid}").json()["total_cents"] == 499900 + 2 * 149950
    assert c.get(f"/vendors/{v2}/sales").json()["revenue_cents"] >= 2 * 149950

    # stock exhausted for p2 -> oversell rejected, no order created
    assert c.post("/web/orders",
                  data={"customer": "Web Customer", f"qty_{p2['id']}": "1"}
                  ).status_code == 409
    assert c.post("/web/orders", data={"customer": "Web Customer"}).status_code == 400


def test_web_validation_and_escaping():
    assert c.post("/web/products",
                  data={"vendor_id": 999999, "name": "X", "price": "1.00"}
                  ).status_code == 404
    vendors = c.get("/vendors").json()["vendors"]
    if vendors:
        vid = vendors[0]["id"]
        for price in ("-1", "1.234", "abc"):
            assert c.post("/web/products",
                          data={"vendor_id": vid, "name": "X", "price": price}
                          ).status_code == 400
    assert c.get("/web/orders/999999").status_code == 404
    assert c.get("/web/vendors/999999").status_code == 404

    payload = f"<script>alert('{uuid.uuid4().hex[:6]}')</script>"
    c.post("/web/vendors", data={"name": payload, "email": "xss@example.com"},
           follow_redirects=False)
    page = c.get("/").text
    assert payload not in page and "&lt;script&gt;" in page
