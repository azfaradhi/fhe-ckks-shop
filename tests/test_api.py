import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from server.app import create_app
from tests.conftest import DISCOUNTS, PRODUCTS, TOLERANCE
from tests.sim_client import SimClient


def approx(value):
    return pytest.approx(value, abs=TOLERANCE)


def snapshot(db_path):
    conn = sqlite3.connect(db_path)
    try:
        return (conn.execute("SELECT user_id, balance_ct FROM accounts ORDER BY user_id").fetchall(),
                conn.execute("SELECT * FROM transactions ORDER BY seq").fetchall())
    finally:
        conn.close()


def test_reference_flow(http, profile):
    me = SimClient(profile)
    assert me.activate(http, "alice").status_code == 201
    assert me.balance(http, "alice") == approx(0)
    assert me.topup(http, "alice", 100000).status_code == 200

    body = me.transact_body("alice", PRODUCTS["P001"], 2, DISCOUNTS["KOMBO"])
    response = http.post("/api/transact", json=body)
    assert response.status_code == 201
    data = response.json()
    assert me.decrypt(data["bill_ct"]) == approx(22000)
    assert me.decrypt(data["balance_ct"]) == approx(78000)

    history = http.get("/api/transactions", params={"user_id": "alice"}).json()["transactions"]
    assert [t["transaction_id"] for t in history] == [data["transaction_id"]]
    assert me.decrypt_slots(history[0]["metadata_ct"])[:3] == pytest.approx([1, 2, 3], abs=1e-3)
    assert me.decrypt(history[0]["bill_ct"]) == approx(22000)


def test_many_operations_do_not_consume_balance_depth(http, profile):
    me = SimClient(profile)
    me.activate(http, "alice")
    expected = 0.0
    for i in range(4):
        me.topup(http, "alice", 50000.25)
        expected += 50000.25
        discount = DISCOUNTS["HEMAT10"] if i % 2 else None
        response = http.post("/api/transact", json=me.transact_body("alice", PRODUCTS["P004"], 1, discount))
        assert response.status_code == 201
        expected -= 17750.5 * (0.9 if discount else 1.0)
        assert me.balance(http, "alice") == approx(expected)


def test_two_users_are_separate(http, profile):
    alice, bob = SimClient(profile), SimClient(profile)
    alice.activate(http, "alice")
    bob.activate(http, "bob")
    alice.topup(http, "alice", 1000)
    bob.topup(http, "bob", 2500)
    assert alice.balance(http, "alice") == approx(1000)
    assert bob.balance(http, "bob") == approx(2500)


def test_activate_twice_is_rejected_and_keeps_balance(http, profile):
    me = SimClient(profile)
    me.activate(http, "alice")
    me.topup(http, "alice", 500)
    assert SimClient(profile).activate(http, "alice").status_code == 409
    assert me.balance(http, "alice") == approx(500)


def test_failed_history_insert_rolls_back_balance(http, db_path, profile):
    me = SimClient(profile)
    me.activate(http, "alice")
    me.topup(http, "alice", 100000)
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TRIGGER fail BEFORE INSERT ON transactions BEGIN SELECT RAISE(ABORT, 'uji'); END")
    conn.commit()
    conn.close()
    before = snapshot(db_path)
    response = http.post("/api/transact", json=me.transact_body("alice", PRODUCTS["P001"], 2))
    assert response.status_code == 500
    assert snapshot(db_path) == before


@pytest.mark.parametrize("change", [{"product_id": "XXX"}, {"discount_code": "XXX"}])
def test_unknown_catalog_entry_changes_nothing(http, db_path, profile, change):
    me = SimClient(profile)
    me.activate(http, "alice")
    before = snapshot(db_path)
    body = {**me.transact_body("alice", PRODUCTS["P001"], 1), **change}
    assert http.post("/api/transact", json=body).status_code == 400
    assert snapshot(db_path) == before


def test_data_survives_server_restart(db_path, profile):
    me = SimClient(profile)
    with TestClient(create_app(db_path=db_path)) as first:
        me.activate(first, "alice")
        me.topup(first, "alice", 100000)
        first.post("/api/transact", json=me.transact_body("alice", PRODUCTS["P001"], 2))
    with TestClient(create_app(db_path=db_path)) as second:
        assert me.balance(second, "alice") == approx(75000)
        assert len(second.get("/api/transactions", params={"user_id": "alice"}).json()["transactions"]) == 1


def test_concurrent_topups_are_not_lost(http, profile):
    me = SimClient(profile)
    me.activate(http, "alice")
    bodies = [{"user_id": "alice", "amount_ct": me.enc64(10.0)} for _ in range(8)]
    with ThreadPoolExecutor(max_workers=8) as pool:
        statuses = list(pool.map(lambda b: http.post("/api/topup", json=b).status_code, bodies))
    assert statuses == [200] * 8
    assert me.balance(http, "alice") == approx(80)


def test_parameters_outside_profiles_are_rejected(http, profile):
    import tenseal.sealapi as seal
    from common import ckks

    params = seal.EncryptionParameters(seal.SCHEME_TYPE.CKKS)
    params.set_poly_modulus_degree(4096)
    params.set_coeff_modulus(seal.CoeffModulus.Create(4096, [36, 36, 37]))
    body = SimClient(profile).activation_body("alice")
    body["params"] = ckks.b64encode(ckks.to_bytes(params))
    assert http.post("/api/activate", json=body).status_code == 400
