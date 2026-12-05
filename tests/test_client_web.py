import base64
import io
import json
import zipfile

import httpx
import pytest
from fastapi.testclient import TestClient

from client.api_client import ApiClient
from client.config import ClientConfig
from client.crypto import CKKSCipher, KEY_FILE_NAMES, generate_key_bundle
from client.keystore import KeyStore
from client.service import ClientService
from client.web import create_client_app
from server.app import create_app


def _make_web_client(tmp_path, *, transport: httpx.BaseTransport | None = None, db_path=None):
    cfg = ClientConfig(
        server_url="http://127.0.0.1:8000",
        data_dir=tmp_path / "client_data",
    )
    if transport is None:
        server_app = create_app(db_path=db_path or (tmp_path / "shop.db"))
        server_client = TestClient(server_app, raise_server_exceptions=False)

        def forward(request: httpx.Request) -> httpx.Response:
            path = request.url.raw_path.decode("ascii")
            resp = server_client.request(
                request.method,
                path,
                content=request.content,
                headers=dict(request.headers),
            )
            return httpx.Response(
                status_code=resp.status_code,
                headers=resp.headers,
                content=resp.content,
            )

        transport = httpx.MockTransport(forward)
    api = ApiClient(cfg, transport=transport)
    ks = KeyStore(cfg.data_dir)
    service = ClientService(cfg, keystore=ks, api_client=api)
    app = create_client_app(cfg, service=service)
    return TestClient(app, base_url="http://127.0.0.1:8001"), service


def _make_zip_b64(entries: dict[str, str | bytes]) -> str:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def test_static_assets_and_security_headers_and_guards(tmp_path):
    client, _ = _make_web_client(tmp_path)
    with client:
        for path in (
            "/",
            "/static/theme/tokens.css",
            "/static/theme/grid.css",
            "/static/theme/components.css",
            "/static/styles.css",
            "/static/js/app.js",
            "/static/js/state.js",
            "/static/js/dom.js",
            "/static/js/api.js",
            "/static/js/accounts.js",
            "/static/js/services.js",
            "/static/js/shop.js",
            "/static/js/inspect.js",
        ):
            resp = client.get(path)
            assert resp.status_code == 200
            assert resp.text.strip()

        status_resp = client.get("/local/status")
        assert status_resp.status_code == 200
        assert status_resp.headers.get("cache-control") == "no-store"

        # TrustedHostMiddleware rejects non-loopback Host header
        bad_host = client.get("/local/status", headers={"Host": "evil.example"})
        assert bad_host.status_code == 400

        # Origin middleware rejects cross-origin POST to /local/*
        bad_origin = client.post(
            "/local/keys/keygen",
            json={"user_id": "alice", "profile": "A"},
            headers={"Origin": "https://evil.example"},
        )
        assert bad_origin.status_code == 403
        assert bad_origin.headers.get("cache-control") == "no-store"

        # Different localhost port origin is also rejected
        wrong_port_origin = client.post(
            "/local/keys/keygen",
            json={"user_id": "alice", "profile": "A"},
            headers={"Origin": "http://127.0.0.1:9999"},
        )
        assert wrong_port_origin.status_code == 403

        # Matching loopback origin is allowed
        ok_origin = client.post(
            "/local/keys/keygen",
            json={"user_id": "alice", "profile": "A"},
            headers={"Origin": "http://127.0.0.1:8001"},
        )
        assert ok_origin.status_code == 200
        assert ok_origin.headers.get("cache-control") == "no-store"

        # Oversized Content-Length (> 32 MiB) is rejected
        too_big = client.post(
            "/local/keys/import",
            content=b"{}",
            headers={
                "Content-Type": "application/json",
                "Content-Length": str(33 * 1024 * 1024),
            },
        )
        assert too_big.status_code == 413
        assert too_big.headers.get("cache-control") == "no-store"


def test_account_ui_distinguishes_login_status_from_server_activation(tmp_path):
    client, _ = _make_web_client(tmp_path)
    with client:
        page = client.get("/").text
        accounts_js = client.get("/static/js/accounts.js").text

    assert "<th>Login Status</th>" in page
    assert 'text: acc.is_active ? "Logged in" : "Log in"' in accounts_js
    assert 'text: acc.is_active ? "Logged in" : "Logged out"' in accounts_js


def test_local_status_profiles_and_server_unreachable(tmp_path):
    client_up, _ = _make_web_client(tmp_path / "up")
    with client_up:
        resp = client_up.get("/local/status")
        assert resp.status_code == 200
        body = resp.json()
        assert body["server_reachable"] is True
        assert body["server_url"] == "http://127.0.0.1:8000"
        assert body["server_error"] is None
        assert body["server_info"]["library"] == "TenSEAL"
        assert "A" in body["profiles"] and "B" in body["profiles"]
        for prof in body["profiles"].values():
            assert set(prof.keys()) == {
                "poly_modulus_degree",
                "coeff_mod_bit_sizes",
                "scale_bits",
                "slot_count",
            }
            assert isinstance(prof["coeff_mod_bit_sizes"], list)
        assert body["id_tolerance"] == 0.01
        assert body["negative_threshold"] == -0.01

    def dead_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    client_down, _ = _make_web_client(
        tmp_path / "down", transport=httpx.MockTransport(dead_handler)
    )
    with client_down:
        resp = client_down.get("/local/status")
        assert resp.status_code == 200
        body = resp.json()
        assert body["server_reachable"] is False
        assert body["server_info"] is None
        assert "server tidak dapat dihubungi" in body["server_error"]

        cat_resp = client_down.get("/local/catalog")
        assert cat_resp.status_code == 503
        assert cat_resp.json()["error"] == "server tidak dapat dihubungi"
        assert cat_resp.headers.get("cache-control") == "no-store"


def test_key_lifecycle_export_download_and_zip_import_validation(tmp_path):
    client, _ = _make_web_client(tmp_path)
    with client:
        # Keygen + 409 conflict + overwrite backup
        r_gen = client.post("/local/keys/keygen", json={"user_id": "alice", "profile": "A"})
        assert r_gen.status_code == 200
        assert r_gen.json()["profile"] == "A"

        r_conflict = client.post("/local/keys/keygen", json={"user_id": "alice", "profile": "A"})
        assert r_conflict.status_code == 409
        assert r_conflict.json()["code"] == "key_conflict"

        r_overwrite = client.post(
            "/local/keys/keygen",
            json={"user_id": "alice", "profile": "A", "overwrite": True},
        )
        assert r_overwrite.status_code == 200
        assert "backup_dir" in r_overwrite.json()

        # Validate
        r_val = client.post("/local/keys/validate", json={"user_id": "alice"})
        assert r_val.status_code == 200
        assert r_val.json()["valid"] is True

        # Export hides secret.key unless include_secret=true
        r_exp_pub = client.post(
            "/local/keys/export", json={"user_id": "alice", "include_secret": False}
        )
        assert r_exp_pub.status_code == 200
        assert r_exp_pub.json()["secret_included"] is False
        assert "secret.key" not in r_exp_pub.json()["texts"]

        r_exp_sec = client.post(
            "/local/keys/export", json={"user_id": "alice", "include_secret": True}
        )
        assert r_exp_sec.status_code == 200
        assert r_exp_sec.json()["secret_included"] is True
        exported_texts = r_exp_sec.json()["texts"]
        assert set(exported_texts.keys()) == set(KEY_FILE_NAMES)

        # Download guards: reject secret.key & keys.zip without confirm_secret=true
        for guarded in ("secret.key", "keys.zip"):
            r_deny = client.post(
                "/local/keys/download",
                json={"user_id": "alice", "target": guarded, "confirm_secret": False},
            )
            assert r_deny.status_code == 400
            assert r_deny.headers.get("cache-control") == "no-store"

        # Reject invalid target / path traversal
        for bad_target in ("../secret.key", "evil.txt", "/etc/passwd", "keys/alice/secret.key"):
            r_bad = client.post(
                "/local/keys/download",
                json={"user_id": "alice", "target": bad_target, "confirm_secret": True},
            )
            assert r_bad.status_code == 400

        # Download single public file without confirm_secret
        r_pub_dl = client.post(
            "/local/keys/download",
            json={"user_id": "alice", "target": "params.json", "confirm_secret": False},
        )
        assert r_pub_dl.status_code == 200
        assert r_pub_dl.headers.get("cache-control") == "no-store"
        assert "alice_params.json" in r_pub_dl.headers.get("content-disposition", "")
        assert json.loads(r_pub_dl.text)["profile"] == "A"

        # Download secret.key with confirm_secret=true
        r_sec_dl = client.post(
            "/local/keys/download",
            json={"user_id": "alice", "target": "secret.key", "confirm_secret": True},
        )
        assert r_sec_dl.status_code == 200
        assert r_sec_dl.text == exported_texts["secret.key"]

        # Download keys.zip with confirm_secret=true
        r_zip_dl = client.post(
            "/local/keys/download",
            json={"user_id": "alice", "target": "keys.zip", "confirm_secret": True},
        )
        assert r_zip_dl.status_code == 200
        assert r_zip_dl.headers.get("content-type", "").startswith("application/zip")
        assert r_zip_dl.headers.get("cache-control") == "no-store"
        with zipfile.ZipFile(io.BytesIO(r_zip_dl.content), "r") as zf:
            assert set(zf.namelist()) == set(KEY_FILE_NAMES)

        # Import via texts
        r_imp_txt = client.post(
            "/local/keys/import",
            json={"user_id": "alice_txt", "texts": exported_texts},
        )
        assert r_imp_txt.status_code == 200
        assert r_imp_txt.json()["profile"] == "A"

        # Import via downloaded keys.zip
        zip_b64 = base64.b64encode(r_zip_dl.content).decode("ascii")
        r_imp_zip = client.post(
            "/local/keys/import",
            json={"user_id": "alice_zip", "zip_b64": zip_b64},
        )
        assert r_imp_zip.status_code == 200
        assert r_imp_zip.json()["profile"] == "A"

        # Import via single subfolder zip
        sub_zip_b64 = _make_zip_b64({f"bundle/{k}": v for k, v in exported_texts.items()})
        r_imp_sub = client.post(
            "/local/keys/import",
            json={"user_id": "alice_sub", "zip_b64": sub_zip_b64},
        )
        assert r_imp_sub.status_code == 200

        # Import rejects conflict without overwrite
        r_imp_conflict = client.post(
            "/local/keys/import",
            json={"user_id": "alice_zip", "zip_b64": zip_b64, "overwrite": False},
        )
        assert r_imp_conflict.status_code == 409
        assert r_imp_conflict.json()["code"] == "key_conflict"

        # Reject corrupted zip
        r_bad_zip = client.post(
            "/local/keys/import",
            json={
                "user_id": "bad1",
                "zip_b64": base64.b64encode(b"not a zip").decode("ascii"),
            },
        )
        assert r_bad_zip.status_code == 400

        # Reject zip-slip traversal entry
        slip_entries = {**exported_texts, "../evil.txt": "pwn"}
        r_slip = client.post(
            "/local/keys/import",
            json={"user_id": "bad2", "zip_b64": _make_zip_b64(slip_entries)},
        )
        assert r_slip.status_code == 400

        # Reject inconsistent key pair
        other_texts = generate_key_bundle("A").to_file_texts()
        bad_pair = {**exported_texts, "secret.key": other_texts["secret.key"]}
        r_bad_pair = client.post(
            "/local/keys/import",
            json={"user_id": "bad3", "texts": bad_pair},
        )
        assert r_bad_pair.status_code == 400

        # Reject missing both texts & zip_b64, or providing both
        r_neither = client.post("/local/keys/import", json={"user_id": "bad4"})
        assert r_neither.status_code == 400
        r_both = client.post(
            "/local/keys/import",
            json={"user_id": "bad5", "texts": exported_texts, "zip_b64": zip_b64},
        )
        assert r_both.status_code == 400


def test_five_services_errors_inspect_and_raw_log_via_web(tmp_path):
    client, _ = _make_web_client(tmp_path)
    with client:
        # Catalog works
        r_cat = client.get("/local/catalog")
        assert r_cat.status_code == 200
        assert len(r_cat.json()["products"]) >= 1

        # Activate auto-generates keys and returns zero balance
        r_act = client.post("/local/activate", json={"user_id": "alice", "profile": "A"})
        assert r_act.status_code == 200
        assert abs(r_act.json()["balance"]["raw_value"]) < 0.05

        # Duplicate activate -> 409
        r_dup = client.post("/local/activate", json={"user_id": "alice"})
        assert r_dup.status_code == 409

        # Empty transactions
        r_empty = client.get("/local/transactions")
        assert r_empty.status_code == 200
        assert r_empty.json()["count"] == 0
        assert r_empty.json()["transactions"] == []

        # Topup + invalid topup (400)
        r_bad_topup = client.post("/local/topup", json={"amount": -100})
        assert r_bad_topup.status_code == 400

        r_top = client.post("/local/topup", json={"amount": 100000})
        assert r_top.status_code == 200
        assert abs(r_top.json()["balance"]["raw_value"] - 100000.0) < 0.1

        # Transact reference case: P001 qty=2 KOMBO -> bill 22000, balance 78000
        r_tx = client.post(
            "/local/transact",
            json={"product_id": "P001", "quantity": 2, "discount_code": "KOMBO"},
        )
        assert r_tx.status_code == 200
        assert abs(r_tx.json()["bill"]["raw_value"] - 22000.0) < 0.1
        assert abs(r_tx.json()["balance"]["raw_value"] - 78000.0) < 0.1

        # Check balance
        r_bal = client.get("/local/balance")
        assert r_bal.status_code == 200
        assert abs(r_bal.json()["balance"]["raw_value"] - 78000.0) < 0.1
        alice_ct = r_bal.json()["balance"]["ct_b64"]

        # Transactions list
        r_hist = client.get("/local/transactions")
        assert r_hist.status_code == 200
        assert r_hist.json()["count"] == 1
        assert r_hist.json()["transactions"][0]["metadata"]["product_id"] == "P001"
        assert r_hist.json()["transactions"][0]["metadata"]["discount_code"] == "KOMBO"

        # Switch active account + unactivated 404
        client.post("/local/keys/keygen", json={"user_id": "bob", "profile": "A"})
        r_use = client.post("/local/accounts/use", json={"user_id": "bob"})
        assert r_use.status_code == 200
        assert r_use.json()["is_active"] is True

        r_404 = client.get("/local/balance")
        assert r_404.status_code == 404

        # Unknown local account -> 404
        r_no_local = client.get("/local/balance", params={"user_id": "nobody"})
        assert r_no_local.status_code == 404

        # Inspect cross-key decrypt (bob decrypts alice's balance_ct)
        r_ins = client.post(
            "/local/inspect/decrypt",
            json={"user_id": "bob", "ct_b64": alice_ct, "slots": 3},
        )
        assert r_ins.status_code == 200
        assert r_ins.json()["decrypted"] is True
        assert abs(r_ins.json()["scalar"] - 78000.0) > 1000.0

        # Raw log & download JSONL
        r_log = client.get("/local/raw-log", params={"user_id": "alice", "limit": 2})
        assert r_log.status_code == 200
        assert r_log.json()["count"] == 2
        assert all(e["user_id"] == "alice" for e in r_log.json()["entries"])

        r_log_dl = client.get("/local/raw-log/download")
        assert r_log_dl.status_code == 200
        assert r_log_dl.headers.get("cache-control") == "no-store"
        assert "raw_decryptions.jsonl" in r_log_dl.headers.get("content-disposition", "")
        lines = [json.loads(line) for line in r_log_dl.text.splitlines() if line.strip()]
        assert len(lines) >= 4


def test_partial_metadata_failure_via_web(tmp_path):
    bundle = generate_key_bundle("A")
    valid_bill_ct = CKKSCipher.encrypt_scalar(bundle, 12500.0)
    valid_meta_ct = CKKSCipher.encrypt_vector(bundle, [1.0, 1.0, 0.0])

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/catalog":
            return httpx.Response(
                200,
                json={
                    "products": [
                        {"product_id": "P001", "numeric_id": 1, "name": "Kopi", "price": 12500}
                    ],
                    "discounts": [],
                },
            )
        if request.url.path == "/api/transactions":
            return httpx.Response(
                200,
                json={
                    "user_id": "alice",
                    "transactions": [
                        {
                            "transaction_id": "tx-ok",
                            "created_at": "2026-12-05T00:00:00Z",
                            "bill_ct": valid_bill_ct,
                            "metadata_ct": valid_meta_ct,
                        },
                        {
                            "transaction_id": "tx-bad",
                            "created_at": "2026-12-05T00:01:00Z",
                            "bill_ct": valid_bill_ct,
                            "metadata_ct": "not-valid-base64!!!",
                        },
                    ],
                },
            )
        return httpx.Response(404, json={"error": "not found"})

    client, service = _make_web_client(tmp_path, transport=httpx.MockTransport(handler))
    service.keystore.save_account_keys("alice", bundle, activated=True, set_active=True)

    with client:
        resp = client.get("/local/transactions", params={"user_id": "alice"})
        assert resp.status_code == 200
        txs = resp.json()["transactions"]
        assert len(txs) == 2
        assert txs[0]["metadata"]["recovery_ok"] is True
        assert txs[1]["metadata"]["recovery_ok"] is False
        assert txs[1]["bill"]["ok"] is True


def test_frontend_markup_and_js_offline_contract(tmp_path):
    client, _ = _make_web_client(tmp_path)
    with client:
        html = client.get("/").text
        css = client.get("/static/styles.css").text
        assert '<script type="module" src="/static/js/app.js"></script>' in html
        assert client.get("/static/app.js").status_code == 404

        js_modules = {}
        for mod in ("app.js", "state.js", "dom.js", "api.js", "accounts.js", "services.js", "shop.js", "inspect.js"):
            resp = client.get(f"/static/js/{mod}")
            assert resp.status_code == 200
            assert "javascript" in resp.headers.get("content-type", "")
            js_modules[mod] = resp.text

        all_js = "\n".join(js_modules.values())

        shop_js = js_modules["shop.js"]
        assert "value: p.product_id" in shop_js
        assert "text: `${p.name} (Rp ${formatNumber(Number(p.price))})`" in shop_js

        # Semantic structure and all 6 tabs present
        for tab in ("accounts", "activate", "balance-topup", "transact", "transactions", "inspect"):
            assert f'data-tab="{tab}"' in html
            assert f'data-panel="{tab}"' in html

        # No inline styles and no external CDN URLs (100% offline)
        assert 'style="' not in html
        assert "http://" not in html and "https://" not in html
        assert "http://" not in css and "https://" not in css
        assert "http://" not in all_js and "https://" not in all_js

        # Required functional endpoints and safe DOM rendering across js modules
        assert "renderCipherPair" in js_modules["dom.js"]
        assert "Insufficient balance (negative balance)" in js_modules["dom.js"]
        assert "No transaction history for this account yet." in js_modules["shop.js"]
        assert ".innerHTML" not in all_js
        # Activate must clear previous account results before refreshing status
        svc_js = js_modules["services.js"]
        act_idx = svc_js.index("async function handleActivateSubmit")
        act_end = svc_js.index("async function handleCheckBalance")
        act_fn = svc_js[act_idx:act_end]
        assert "clearAccountScopedResults();" in act_fn
        assert act_fn.index("clearAccountScopedResults();") < act_fn.index("await refreshStatus();")

        # Raw log active filter must not leak all accounts when no active account is selected
        insp_js = js_modules["inspect.js"]
        log_idx = insp_js.index("async function loadRawLog")
        log_end = insp_js.index("async function handleDownloadRawLog")
        log_fn = insp_js[log_idx:log_end]
        assert 'filterMode === "active" && !activeObj' in log_fn
        for endpoint in (
            "/local/status",
            "/local/catalog",
            "/local/accounts/use",
            "/local/keys/keygen",
            "/local/keys/validate",
            "/local/keys/export",
            "/local/keys/download",
            "/local/keys/import",
            "/local/activate",
            "/local/balance",
            "/local/topup",
            "/local/transact",
            "/local/transactions",
            "/local/inspect/decrypt",
            "/local/raw-log",
            "/local/raw-log/download",
        ):
            assert endpoint in all_js


def test_review_fixes_security_zip_edges_and_nonfinite_inspect(tmp_path):
    import tenseal.sealapi as seal
    from common import ckks

    client, service = _make_web_client(tmp_path)
    with client:
        # Valid localhost and IPv6 loopback Host + Origin
        r_local = client.post(
            "/local/keys/keygen",
            json={"user_id": "alice", "profile": "A"},
            headers={"Host": "localhost:8001", "Origin": "http://localhost:8001"},
        )
        assert r_local.status_code == 200

        r_v6 = client.get("/local/status", headers={"Host": "[::1]:8001"})
        assert r_v6.status_code == 200
        r_v6_post = client.post(
            "/local/accounts/use",
            json={"user_id": "alice"},
            headers={"Host": "[::1]:8001", "Origin": "http://[::1]:8001"},
        )
        assert r_v6_post.status_code == 200

        # Malformed Origin headers must return 403 (never 500) with Cache-Control: no-store
        for bad_origin in (
            "http://127.0.0.1:99999",
            "http://127.0.0.1:abc",
            "http://[::1",
            "http://127.0.0.1:0",
        ):
            r_bad_o = client.post(
                "/local/accounts/use",
                json={"user_id": "alice"},
                headers={"Origin": bad_origin},
            )
            assert r_bad_o.status_code == 403
            assert r_bad_o.headers.get("cache-control") == "no-store"

        # StrictBool and type validation must return 400 without echoing values
        r_bool_amt = client.post("/local/topup", json={"amount": True})
        assert r_bool_amt.status_code == 400
        r_str_confirm = client.post(
            "/local/keys/download",
            json={"user_id": "alice", "target": "secret.key", "confirm_secret": "yes"},
        )
        assert r_str_confirm.status_code == 400
        assert "yes" not in r_str_confirm.text

        exported_texts = client.post(
            "/local/keys/export", json={"user_id": "alice", "include_secret": True}
        ).json()["texts"]

        # Corrupt ZIP member CRC / deflate bytes must return 400 (never 500)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for k, v in exported_texts.items():
                zf.writestr(k, v)
        corrupt_zip = bytearray(buf.getvalue())
        # Corrupt compressed bytes of the member payload while keeping ZIP structure openable
        idx = corrupt_zip.find(b"params.json")
        corrupt_zip[idx + len(b"params.json") + 2] ^= 0xFF
        r_corrupt = client.post(
            "/local/keys/import",
            json={
                "user_id": "corrupt_u",
                "zip_b64": base64.b64encode(bytes(corrupt_zip)).decode("ascii"),
            },
        )
        assert r_corrupt.status_code == 400

        # Symlink inside ZIP must return 400
        sym_buf = io.BytesIO()
        with zipfile.ZipFile(sym_buf, "w") as zf:
            for k, v in exported_texts.items():
                zf.writestr(k, v)
            zi = zipfile.ZipInfo("link_secret")
            zi.create_system = 3
            zi.external_attr = (0o120777 << 16)
            zf.writestr(zi, "/etc/passwd")
        r_sym = client.post(
            "/local/keys/import",
            json={
                "user_id": "sym_u",
                "zip_b64": base64.b64encode(sym_buf.getvalue()).decode("ascii"),
            },
        )
        assert r_sym.status_code == 400

        # Nested too deep (a/b/params.json) and split folders must return 400
        r_deep = client.post(
            "/local/keys/import",
            json={
                "user_id": "deep_u",
                "zip_b64": _make_zip_b64({f"a/b/{k}": v for k, v in exported_texts.items()}),
            },
        )
        assert r_deep.status_code == 400

        split_entries = {
            "f1/params.json": exported_texts["params.json"],
            "f2/secret.key": exported_texts["secret.key"],
            "f2/public.key": exported_texts["public.key"],
            "f2/relin.key": exported_texts["relin.key"],
        }
        r_split = client.post(
            "/local/keys/import",
            json={"user_id": "split_u", "zip_b64": _make_zip_b64(split_entries)},
        )
        assert r_split.status_code == 400

        # Benign __MACOSX resource entries are ignored
        mac_entries = {**exported_texts, "__MACOSX/._params.json": "junk"}
        r_mac = client.post(
            "/local/keys/import",
            json={"user_id": "mac_u", "zip_b64": _make_zip_b64(mac_entries)},
        )
        assert r_mac.status_code == 200

        # Non-finite CKKS decryption output in /local/inspect/decrypt must return 200 decrypted=False (never 500)
        bundle = service.keystore.load_account_bundle("alice")
        enc = seal.CKKSEncoder(bundle.context)
        encryptor = seal.Encryptor(bundle.context, bundle.public_key)
        pt = seal.Plaintext()
        enc.encode(1.0, bundle.profile.scale, pt)
        ct = seal.Ciphertext()
        encryptor.encrypt(pt, ct)
        ct.scale = 1e-320  # Forces overflow to inf on decode
        inf_ct_b64 = ckks.b64encode(ckks.to_bytes(ct))

        r_inf = client.post(
            "/local/inspect/decrypt",
            json={"user_id": "alice", "ct_b64": inf_ct_b64, "slots": 3},
        )
        assert r_inf.status_code == 200
        body_inf = r_inf.json()
        assert body_inf["decrypted"] is False
        assert body_inf["error"]
        # Raw log remains strict valid JSON (no NaN/Infinity tokens)
        raw_text = client.get("/local/raw-log/download").text
        assert "Infinity" not in raw_text and "NaN" not in raw_text
        for line in raw_text.splitlines():
            if line.strip():
                json.loads(line)
