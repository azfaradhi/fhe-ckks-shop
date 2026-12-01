from tests.conftest import PRODUCTS
from tests.sim_client import SimClient
from tests.test_api import snapshot


def test_u10_inactive_account(http, db_path, profile, record):
    me = SimClient(profile)
    before = snapshot(db_path)
    responses = {
        "CheckBalance": http.get("/api/balance", params={"user_id": "ghost"}),
        "Topup": me.topup(http, "ghost", 100),
        "Transact": http.post("/api/transact", json=me.transact_body("ghost", PRODUCTS["P001"], 1)),
        "GetTransact": http.get("/api/transactions", params={"user_id": "ghost"}),
        "BatchBill": http.post("/api/batch-bill", json={
            "user_id": "ghost", "items": [{"product_id": "P001"}], "quantity_ct": me.enc64([1.0])}),
    }
    actual = {name: {"status": r.status_code, "body": r.json()} for name, r in responses.items()}
    record("U10", profile, {"user_id": "ghost"}, ["panggil tiap layanan tanpa Activate"],
           {"status": 404, "data_berubah": False},
           {"layanan": actual, "data_berubah": snapshot(db_path) != before})

    assert {r["status"] for r in actual.values()} == {404}
    assert snapshot(db_path) == before
