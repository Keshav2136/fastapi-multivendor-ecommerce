import os, tempfile
os.environ["SHOP_DB"] = tempfile.mktemp(suffix=".db")
from fastapi.testclient import TestClient
from app.main import app
c = TestClient(app)

def test_multivendor_order():
    assert c.get("/healthz").json() == {"status": "ok"}
    v1 = c.post("/vendors", json={"name": "Alpha", "email": "a@x.in"}).json()
    v2 = c.post("/vendors", json={"name": "Beta", "email": "b@x.in"}).json()
    assert c.post("/vendors", json={"name": "Alpha", "email": "a2@x.in"}).status_code == 409
    p1 = c.post("/products", json={"vendor_id": v1["id"], "name": "Keyboard", "price_cents": 499900, "stock": 5}).json()
    p2 = c.post("/products", json={"vendor_id": v2["id"], "name": "Mouse", "price_cents": 149900, "stock": 2}).json()
    assert c.post("/products", json={"vendor_id": 999, "name": "X", "price_cents": 1}).status_code == 404
    o = c.post("/orders", json={"customer": "Keshav", "items": [
        {"product_id": p1["id"], "qty": 1}, {"product_id": p2["id"], "qty": 2}]})
    assert o.status_code == 201
    assert o.json()["total_cents"] == 499900 + 2*149900
    assert o.json()["vendor_ids"] == sorted([v1["id"], v2["id"]])
    # stock exhausted for p2 -> oversell rejected
    assert c.post("/orders", json={"customer": "K", "items": [{"product_id": p2["id"], "qty": 1}]}).status_code == 409
    assert c.get(f"/vendors/{v2['id']}/sales").json()["revenue_cents"] == 2*149900
    assert c.get(f"/orders/{o.json()['id']}").json()["total_cents"] == o.json()["total_cents"]
