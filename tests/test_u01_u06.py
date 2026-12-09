import base64
import http.server
import json
import threading
import urllib.error
import urllib.request
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterator

from client.service import snippet_b64
from tests.conftest import DISCOUNTS, PRODUCTS, TOLERANCE
from tests.test_client_integration import (
    _free_port,
    _run_client_web_server,
    _start_server,
    _stop_proc,
)

LARGE_B64_KEYS = frozenset({"params", "public_key", "relin_key"})


def _summarize_json(value: Any) -> Any:
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in value.items():
            if isinstance(v, str) and (k in LARGE_B64_KEYS or k.endswith("_ct")):
                out[k] = {"snippet": snippet_b64(v), "length_chars": len(v)}
            else:
                out[k] = _summarize_json(v)
        return out
    if isinstance(value, list):
        return [_summarize_json(item) for item in value]
    return value


def _error_metrics(expected: Decimal, actual_raw: float) -> dict[str, Any]:
    raw_dec = Decimal(str(actual_raw))
    e_abs = abs(expected - raw_dec)
    if expected == 0:
        e_rel: float | str = "tidak terdefinisi"
    else:
        e_rel = float(e_abs / abs(expected))
    return {
        "acuan_decimal": str(expected),
        "raw_value": actual_raw,
        "e_abs": float(e_abs),
        "e_rel": e_rel,
    }


def _decimal_bill(product_id: str, qty: Decimal, discount_code: str | None) -> Decimal:
    price = Decimal(str(PRODUCTS[product_id]["price"]))
    if discount_code is None:
        return price * qty
    rule = DISCOUNTS[discount_code]
    percent = Decimal(str(rule["percent"]))
    fixed = Decimal(str(rule["fixed"]))
    return (price * qty * (Decimal("1") - percent)) - fixed


@contextmanager
def _capture_proxy(target_url: str) -> Iterator[tuple[str, list[dict[str, Any]]]]:
    captured: list[dict[str, Any]] = []
    lock = threading.Lock()

    class CaptureHandler(http.server.BaseHTTPRequestHandler):
        def _forward(self):
            length = int(self.headers.get("Content-Length", "0") or "0")
            body = self.rfile.read(length) if length > 0 else b""
            req = urllib.request.Request(
                f"{target_url}{self.path}",
                data=body if self.command == "POST" else None,
                method=self.command,
                headers={
                    k: v
                    for k, v in self.headers.items()
                    if k.lower() not in ("host", "content-length")
                },
            )
            if self.command == "POST":
                req.add_header("Content-Type", self.headers.get("Content-Type", "application/json"))
            status = 500
            resp_bytes = b""
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:
                    status = resp.status
                    resp_bytes = resp.read()
            except urllib.error.HTTPError as err:
                status = err.code
                resp_bytes = err.read()

            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(resp_bytes)))
            self.end_headers()
            self.wfile.write(resp_bytes)

            req_json = None
            if body:
                try:
                    req_json = _summarize_json(json.loads(body.decode("utf-8")))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    req_json = None
            resp_json = None
            if resp_bytes:
                try:
                    resp_json = _summarize_json(json.loads(resp_bytes.decode("utf-8")))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    resp_json = None
            with lock:
                captured.append(
                    {
                        "method": self.command,
                        "path": self.path,
                        "request": req_json,
                        "status": status,
                        "response": resp_json,
                    }
                )

        def do_GET(self):
            self._forward()

        def do_POST(self):
            self._forward()

        def log_message(self, format, *args):
            pass

    proxy = http.server.ThreadingHTTPServer(("127.0.0.1", 0), CaptureHandler)
    proxy_url = f"http://127.0.0.1:{proxy.server_address[1]}"
    thread = threading.Thread(target=proxy.serve_forever, daemon=True)
    thread.start()
    try:
        yield proxy_url, captured
    finally:
        proxy.shutdown()
        proxy.server_close()


def _find_example(captured: list[dict[str, Any]], method: str, path_prefix: str) -> dict[str, Any]:
    for item in captured:
        if item["method"] == method and item["path"].startswith(path_prefix):
            return item
    raise AssertionError(f"Contoh payload {method} {path_prefix} tidak terekam")


def test_u01_activate_zero_balance(tmp_path: Path, profile: str, record):
    db_path = tmp_path / "u01.db"
    client_dir = tmp_path / "client_u01"
    server_proc, server_url = _start_server(db_path, _free_port())
    try:
        with _capture_proxy(server_url) as (proxy_url, captured):
            with _run_client_web_server(proxy_url, client_dir) as web:
                r_act = web.post(
                    "/local/activate", json={"user_id": "alice", "profile": profile}
                )
                assert r_act.status_code == 200
                act_data = r_act.json()

                r_bal = web.get("/local/balance", params={"user_id": "alice"})
                assert r_bal.status_code == 200
                bal_data = r_bal.json()
    finally:
        _stop_proc(server_proc)

    raw_val = bal_data["balance"]["raw_value"]
    is_neg = bal_data["balance"]["is_negative"]
    metrics = _error_metrics(Decimal("0"), raw_val)

    examples = {
        "activate": _find_example(captured, "POST", "/api/activate"),
        "check_balance": _find_example(captured, "GET", "/api/balance"),
    }
    record(
        "U01",
        profile,
        {"user_id": "alice", "profil": profile, "saldo_awal": 0},
        [
            "jalankan proses server dan proses klien web secara terpisah",
            "aktivasi akun alice dengan enkripsi saldo awal nol (POST /local/activate)",
            "panggil CheckBalance (GET /local/balance) dan dekripsi saldo di klien",
        ],
        {"toleransi": TOLERANCE, "saldo_mendekati_nol": True, "is_negative": False},
        {
            "activate_status": act_data["status"],
            "activate_raw_value": act_data["balance"]["raw_value"],
            "raw_value": raw_val,
            "is_negative": is_neg,
            "galat": metrics,
        },
        examples=examples,
    )

    assert metrics["e_abs"] <= TOLERANCE
    assert is_neg is False


def test_u02_restart_and_import_keys_persistence(tmp_path: Path, profile: str, record):
    db_path = tmp_path / "u02.db"
    client_dir_1 = tmp_path / "client_u02_first"
    client_dir_2 = tmp_path / "client_u02_restored"

    expected_topup = Decimal("100000")
    expected_bill = _decimal_bill("P001", Decimal("2"), "KOMBO")
    expected_bal = expected_topup - expected_bill

    server_proc1, server_url1 = _start_server(db_path, _free_port())
    try:
        with _run_client_web_server(server_url1, client_dir_1) as web1:
            assert web1.post("/local/activate", json={"user_id": "alice", "profile": profile}).status_code == 200
            assert web1.post("/local/topup", json={"amount": 100000, "user_id": "alice"}).status_code == 200
            r_tx = web1.post(
                "/local/transact",
                json={"product_id": "P001", "quantity": 2, "discount_code": "KOMBO", "user_id": "alice"},
            )
            assert r_tx.status_code == 200
            pre_tx = r_tx.json()

            r_zip = web1.post(
                "/local/keys/download",
                json={"user_id": "alice", "target": "keys.zip", "confirm_secret": True},
            )
            assert r_zip.status_code == 200
            zip_b64 = base64.b64encode(r_zip.content).decode("ascii")
    finally:
        _stop_proc(server_proc1)

    # Restart BOTH server and client (with a brand-new empty CLIENT_DATA_DIR)
    server_proc2, server_url2 = _start_server(db_path, _free_port())
    try:
        with _capture_proxy(server_url2) as (proxy_url2, captured2):
            with _run_client_web_server(proxy_url2, client_dir_2) as web2:
                r_imp = web2.post(
                    "/local/keys/import",
                    json={"user_id": "alice", "zip_b64": zip_b64},
                )
                assert r_imp.status_code == 200

                r_bal = web2.get("/local/balance", params={"user_id": "alice"})
                assert r_bal.status_code == 200
                bal_after = r_bal.json()

                r_hist = web2.get("/local/transactions", params={"user_id": "alice"})
                assert r_hist.status_code == 200
                hist_after = r_hist.json()
    finally:
        _stop_proc(server_proc2)

    raw_bal = bal_after["balance"]["raw_value"]
    bal_metrics = _error_metrics(expected_bal, raw_bal)
    tx0 = hist_after["transactions"][0]
    raw_bill = tx0["bill"]["raw_value"]
    bill_metrics = _error_metrics(expected_bill, raw_bill)

    examples = {
        "check_balance_setelah_restart": _find_example(captured2, "GET", "/api/balance"),
        "get_transactions_setelah_restart": _find_example(captured2, "GET", "/api/transactions"),
    }
    record(
        "U02",
        profile,
        {
            "user_id": "alice",
            "topup": 100000,
            "transaksi": {"product_id": "P001", "quantity": 2, "discount_code": "KOMBO"},
        },
        [
            "aktifkan alice, topup 100000, dan beli P001 qty 2 dengan KOMBO",
            "ekspor 4 berkas kunci sebagai keys.zip (POST /local/keys/download)",
            "hentikan server dan klien, lalu jalankan ulang keduanya dengan CLIENT_DATA_DIR baru",
            "impor kunci lama tanpa keygen baru (POST /local/keys/import)",
            "panggil CheckBalance dan GetTransact untuk memverifikasi dekripsi tetap berhasil",
        ],
        {
            "saldo_acuan": str(expected_bal),
            "tagihan_acuan": str(expected_bill),
            "jumlah_riwayat": 1,
            "metadata_pulih": {"product_id": "P001", "quantity_rounded": 2, "discount_code": "KOMBO"},
            "toleransi": TOLERANCE,
        },
        {
            "sebelum_restart_raw_balance": pre_tx["balance"]["raw_value"],
            "raw_value": raw_bal,
            "galat_saldo": bal_metrics,
            "riwayat_count": hist_after["count"],
            "riwayat_bill_raw_value": raw_bill,
            "galat_tagihan": bill_metrics,
            "riwayat_metadata": {
                "recovery_ok": tx0["metadata"]["recovery_ok"],
                "product_id": tx0["metadata"]["product_id"],
                "quantity_rounded": tx0["metadata"]["quantity_rounded"],
                "discount_code": tx0["metadata"]["discount_code"],
                "raw_slots": tx0["metadata"]["raw_slots"],
            },
        },
        examples=examples,
    )

    assert bal_metrics["e_abs"] <= TOLERANCE
    assert bill_metrics["e_abs"] <= TOLERANCE
    assert hist_after["count"] == 1
    assert tx0["metadata"]["recovery_ok"] is True
    assert tx0["metadata"]["product_id"] == "P001"
    assert tx0["metadata"]["quantity_rounded"] == 2
    assert tx0["metadata"]["discount_code"] == "KOMBO"


def test_u03_multi_account_cross_key_isolation(tmp_path: Path, profile: str, record):
    db_path = tmp_path / "u03.db"
    client_dir = tmp_path / "client_u03"
    server_proc, server_url = _start_server(db_path, _free_port())
    try:
        with _capture_proxy(server_url) as (proxy_url, captured):
            with _run_client_web_server(proxy_url, client_dir) as web:
                assert web.post("/local/activate", json={"user_id": "alice", "profile": profile}).status_code == 200
                assert web.post("/local/topup", json={"amount": 50000, "user_id": "alice"}).status_code == 200

                assert web.post("/local/activate", json={"user_id": "bob", "profile": profile}).status_code == 200
                assert web.post("/local/topup", json={"amount": 9000, "user_id": "bob"}).status_code == 200

                bal_alice = web.get("/local/balance", params={"user_id": "alice"}).json()
                bal_bob = web.get("/local/balance", params={"user_id": "bob"}).json()

                cross_dec = web.post(
                    "/local/inspect/decrypt",
                    json={"user_id": "bob", "ct_b64": bal_alice["balance"]["ct_b64"], "slots": 3},
                ).json()
    finally:
        _stop_proc(server_proc)

    alice_raw = bal_alice["balance"]["raw_value"]
    bob_raw = bal_bob["balance"]["raw_value"]
    wrong_scalar = cross_dec["scalar"]
    alice_metrics = _error_metrics(Decimal("50000"), alice_raw)
    bob_metrics = _error_metrics(Decimal("9000"), bob_raw)

    examples = {
        "balance_alice": _find_example(captured, "GET", "/api/balance?user_id=alice"),
        "balance_bob": _find_example(captured, "GET", "/api/balance?user_id=bob"),
    }
    record(
        "U03",
        profile,
        {"akun": [{"user_id": "alice", "topup": 50000}, {"user_id": "bob", "topup": 9000}]},
        [
            "aktifkan dua akun berbeda kunci (alice dan bob) pada profil yang sama",
            "topup alice 50000 dan bob 9000 lalu cek saldo masing-masing",
            "coba dekripsi balance_ct milik alice memakai secret.key milik bob (POST /local/inspect/decrypt)",
        ],
        {
            "alice_acuan": "50000",
            "bob_acuan": "9000",
            "lintas_kunci_tidak_pulih": True,
            "toleransi": TOLERANCE,
        },
        {
            "alice_raw_value": alice_raw,
            "alice_galat": alice_metrics,
            "bob_raw_value": bob_raw,
            "bob_galat": bob_metrics,
            "lintas_kunci_bob_atas_alice": {
                "decrypted": cross_dec["decrypted"],
                "raw_scalar": wrong_scalar,
                "raw_slots": cross_dec["slots"],
                "selisih_dari_alice": abs(wrong_scalar - 50000.0) if wrong_scalar is not None else None,
            },
        },
        examples=examples,
    )

    assert alice_metrics["e_abs"] <= TOLERANCE
    assert bob_metrics["e_abs"] <= TOLERANCE
    assert wrong_scalar is None or abs(wrong_scalar - 50000.0) > TOLERANCE


def test_u04_repeated_topups_integer_and_decimal(tmp_path: Path, profile: str, record):
    db_path = tmp_path / "u04.db"
    client_dir = tmp_path / "client_u04"
    amounts = [Decimal("50000"), Decimal("12500.75"), Decimal("37499.25")]

    step_results: list[dict[str, Any]] = []
    running = Decimal("0")

    server_proc, server_url = _start_server(db_path, _free_port())
    try:
        with _capture_proxy(server_url) as (proxy_url, captured):
            with _run_client_web_server(proxy_url, client_dir) as web:
                assert web.post("/local/activate", json={"user_id": "alice", "profile": profile}).status_code == 200
                for amt in amounts:
                    running += amt
                    r_top = web.post(
                        "/local/topup",
                        json={"amount": float(amt), "user_id": "alice"},
                    )
                    assert r_top.status_code == 200
                    raw_val = r_top.json()["balance"]["raw_value"]
                    metrics = _error_metrics(running, raw_val)
                    step_results.append(
                        {
                            "nominal": str(amt),
                            **metrics,
                        }
                    )
    finally:
        _stop_proc(server_proc)

    topup_examples = [c for c in captured if c["method"] == "POST" and c["path"].startswith("/api/topup")]
    record(
        "U04",
        profile,
        {"user_id": "alice", "topup_berulang": [str(a) for a in amounts]},
        [
            "aktifkan alice dengan saldo awal 0",
            "lakukan topup berturut-turut: 50000, 12500.75, dan 37499.25",
            "bandingkan hasil dekripsi mentah tiap langkah terhadap penjumlahan acuan Decimal",
        ],
        {"saldo_akhir_acuan": str(running), "toleransi": TOLERANCE},
        {
            "rangkaian_topup": step_results,
            "raw_value": step_results[-1]["raw_value"],
            "galat_akhir": {
                "e_abs": step_results[-1]["e_abs"],
                "e_rel": step_results[-1]["e_rel"],
            },
        },
        examples={"topup_pertama": topup_examples[0], "topup_desimal": topup_examples[1]},
    )

    for step in step_results:
        assert step["e_abs"] <= TOLERANCE


def test_u05_all_discount_types_and_history(tmp_path: Path, profile: str, record):
    db_path = tmp_path / "u05.db"
    client_dir = tmp_path / "client_u05"
    initial_topup = Decimal("200000")
    plan = [
        {"jenis": "persentase", "product_id": "P001", "quantity": Decimal("2"), "discount_code": "HEMAT10"},
        {"jenis": "potongan_tetap", "product_id": "P002", "quantity": Decimal("3"), "discount_code": "POTONG500"},
        {"jenis": "kombinasi", "product_id": "P001", "quantity": Decimal("2"), "discount_code": "KOMBO"},
    ]

    tx_records: list[dict[str, Any]] = []
    running_bal = initial_topup

    server_proc, server_url = _start_server(db_path, _free_port())
    try:
        with _capture_proxy(server_url) as (proxy_url, captured):
            with _run_client_web_server(proxy_url, client_dir) as web:
                assert web.post("/local/activate", json={"user_id": "alice", "profile": profile}).status_code == 200
                assert web.post("/local/topup", json={"amount": float(initial_topup), "user_id": "alice"}).status_code == 200

                for item in plan:
                    exp_bill = _decimal_bill(item["product_id"], item["quantity"], item["discount_code"])
                    running_bal -= exp_bill
                    r_tx = web.post(
                        "/local/transact",
                        json={
                            "product_id": item["product_id"],
                            "quantity": float(item["quantity"]),
                            "discount_code": item["discount_code"],
                            "user_id": "alice",
                        },
                    )
                    assert r_tx.status_code == 200
                    body = r_tx.json()
                    tx_records.append(
                        {
                            "jenis_diskon": item["jenis"],
                            "transaction_id": body["transaction_id"],
                            "product_id": item["product_id"],
                            "quantity": str(item["quantity"]),
                            "discount_code": item["discount_code"],
                            "tagihan": _error_metrics(exp_bill, body["bill"]["raw_value"]),
                            "saldo": _error_metrics(running_bal, body["balance"]["raw_value"]),
                        }
                    )

                hist = web.get("/local/transactions", params={"user_id": "alice"}).json()
    finally:
        _stop_proc(server_proc)

    history_summary = []
    for tx_item, exp_item in zip(hist["transactions"], plan):
        exp_bill = _decimal_bill(exp_item["product_id"], exp_item["quantity"], exp_item["discount_code"])
        history_summary.append(
            {
                "transaction_id": tx_item["transaction_id"],
                "metadata": {
                    "recovery_ok": tx_item["metadata"]["recovery_ok"],
                    "product_id": tx_item["metadata"]["product_id"],
                    "product_name": tx_item["metadata"]["product_name"],
                    "quantity_rounded": tx_item["metadata"]["quantity_rounded"],
                    "discount_code": tx_item["metadata"]["discount_code"],
                    "raw_slots": tx_item["metadata"]["raw_slots"],
                },
                "tagihan": _error_metrics(exp_bill, tx_item["bill"]["raw_value"]),
            }
        )

    examples = {
        "transact": _find_example(captured, "POST", "/api/transact"),
        "get_transactions": _find_example(captured, "GET", "/api/transactions"),
    }
    record(
        "U05",
        profile,
        {
            "user_id": "alice",
            "topup_awal": str(initial_topup),
            "transaksi": [
                {
                    "jenis": p["jenis"],
                    "product_id": p["product_id"],
                    "quantity": str(p["quantity"]),
                    "discount_code": p["discount_code"],
                }
                for p in plan
            ],
        },
        [
            "aktifkan alice dan topup 200000",
            "lakukan tiga transaksi terpisah: HEMAT10 (persentase), POTONG500 (potongan tetap), dan KOMBO (kombinasi)",
            "periksa tagihan, saldo akhir, serta seluruh isi riwayat GetTransact",
        ],
        {"saldo_akhir_acuan": str(running_bal), "jumlah_riwayat": 3, "toleransi": TOLERANCE},
        {
            "transaksi": tx_records,
            "raw_value": tx_records[-1]["saldo"]["raw_value"],
            "riwayat_count": hist["count"],
            "riwayat": history_summary,
        },
        examples=examples,
    )

    assert hist["count"] == 3
    for rec_tx in tx_records:
        assert rec_tx["tagihan"]["e_abs"] <= TOLERANCE
        assert rec_tx["saldo"]["e_abs"] <= TOLERANCE
    for h_item, exp_item in zip(history_summary, plan):
        assert h_item["metadata"]["recovery_ok"] is True
        assert h_item["metadata"]["product_id"] == exp_item["product_id"]
        assert h_item["metadata"]["quantity_rounded"] == int(exp_item["quantity"])
        assert h_item["metadata"]["discount_code"] == exp_item["discount_code"]
        assert h_item["tagihan"]["e_abs"] <= TOLERANCE


def test_u06_bill_exceeds_balance_negative_detected(tmp_path: Path, profile: str, record):
    db_path = tmp_path / "u06.db"
    client_dir = tmp_path / "client_u06"
    topup_amt = Decimal("10000")
    exp_bill = _decimal_bill("P001", Decimal("2"), None)
    exp_bal = topup_amt - exp_bill

    server_proc, server_url = _start_server(db_path, _free_port())
    try:
        with _capture_proxy(server_url) as (proxy_url, captured):
            with _run_client_web_server(proxy_url, client_dir) as web:
                assert web.post("/local/activate", json={"user_id": "alice", "profile": profile}).status_code == 200
                assert web.post("/local/topup", json={"amount": float(topup_amt), "user_id": "alice"}).status_code == 200
                r_tx = web.post(
                    "/local/transact",
                    json={"product_id": "P001", "quantity": 2, "discount_code": None, "user_id": "alice"},
                )
                assert r_tx.status_code == 200
                tx_data = r_tx.json()

                r_bal = web.get("/local/balance", params={"user_id": "alice"})
                assert r_bal.status_code == 200
                bal_data = r_bal.json()
    finally:
        _stop_proc(server_proc)

    bill_metrics = _error_metrics(exp_bill, tx_data["bill"]["raw_value"])
    bal_metrics = _error_metrics(exp_bal, bal_data["balance"]["raw_value"])

    examples = {
        "topup": _find_example(captured, "POST", "/api/topup"),
        "transact": _find_example(captured, "POST", "/api/transact"),
        "check_balance": _find_example(captured, "GET", "/api/balance"),
    }
    record(
        "U06",
        profile,
        {"user_id": "alice", "topup": str(topup_amt), "product_id": "P001", "quantity": 2},
        [
            "aktifkan alice dan topup 10000",
            "beli P001 (harga 12500) sebanyak 2 tanpa diskon (tagihan 25000 > saldo 10000)",
            "verifikasi server tetap mengurangi saldo menjadi sekitar -15000 dan klien menandai is_negative=True",
        ],
        {"tagihan_acuan": str(exp_bill), "saldo_acuan": str(exp_bal), "is_negative": True, "toleransi": TOLERANCE},
        {
            "tagihan": bill_metrics,
            "transact_is_negative": tx_data["balance"]["is_negative"],
            "raw_value": bal_data["balance"]["raw_value"],
            "is_negative": bal_data["balance"]["is_negative"],
            "galat_saldo": bal_metrics,
        },
        examples=examples,
    )

    assert bill_metrics["e_abs"] <= TOLERANCE
    assert bal_metrics["e_abs"] <= TOLERANCE
    assert tx_data["balance"]["is_negative"] is True
    assert bal_data["balance"]["is_negative"] is True
