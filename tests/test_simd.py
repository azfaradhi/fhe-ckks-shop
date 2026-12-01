import pytest

from tests.conftest import DISCOUNTS, PRODUCTS, TOLERANCE
from tests.sim_client import SimClient
from tests.test_api import snapshot

ITEMS = [("P001", 2, "KOMBO"), ("P002", 3, None), ("P003", 1, "HEMAT10"), ("P004", 4, "POTONG500"),
         ("P001", 5, "SUPER25"), ("P002", 1, "KOMBO"), ("P003", 2, None), ("P004", 7, "HEMAT10")]


def reference(product_id, quantity, code):
    rule = DISCOUNTS.get(code, {"percent": 0, "fixed": 0})
    return PRODUCTS[product_id]["price"] * quantity * (1 - rule["percent"]) - rule["fixed"]


def batch_body(me, items):
    return {"user_id": "alice",
            "items": [{"product_id": p, "discount_code": c} for p, _, c in items],
            "quantity_ct": me.enc64([float(q) for _, q, _ in items])}


@pytest.mark.parametrize("count", [2, 8])
def test_batch_matches_reference(http, db_path, profile, record, count):
    me = SimClient(profile)
    me.activate(http, "alice")
    me.topup(http, "alice", 1000)
    before = snapshot(db_path)
    items = ITEMS[:count]
    response = http.post("/api/batch-bill", json=batch_body(me, items))
    assert response.status_code == 200
    slots = me.decrypt_slots(response.json()["bill_ct"])
    expected = [reference(*item) for item in items]
    errors = [abs(e - a) for e, a in zip(expected, slots)]

    record(f"SIMD_{count}", profile, {"item": items},
           ["enkripsi vektor kuantitas", "panggil /api/batch-bill", "dekripsi tiap slot"],
           {"tagihan": expected, "toleransi": TOLERANCE},
           {"tagihan": slots[:count], "galat_absolut": errors,
            "galat_maks_slot_padding": max(abs(v) for v in slots[count:])})

    assert max(errors) <= TOLERANCE
    assert max(abs(v) for v in slots[count:]) <= TOLERANCE
    assert snapshot(db_path) == before


def test_batch_over_capacity_is_rejected(http, profile):
    me = SimClient(profile)
    me.activate(http, "alice")
    body = batch_body(me, ITEMS[:1])
    body["items"] = body["items"] * (me.profile.slot_count + 1)
    assert http.post("/api/batch-bill", json=body).status_code == 400
