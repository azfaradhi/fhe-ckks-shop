import base64
import hashlib
import http.server
import json
import os
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import httpx
import pytest

from common import ckks


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_ready(url: str, proc: subprocess.Popen, label: str, timeout: float = 20.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            out, err = proc.communicate(timeout=2)
            raise RuntimeError(f"{label} exited early ({proc.returncode}): {out}\n{err}")
        try:
            # Windows menolak koneksi ke port tertutup setelah ~2 detik; /local/status menunggu itu saat server mati.
            with httpx.Client(timeout=5.0) as client:
                resp = client.get(url)
                if resp.status_code == 200:
                    return
        except httpx.RequestError:
            pass
        time.sleep(0.15)
    raise RuntimeError(f"{label} did not become ready at {url} within {timeout}s")


def _stop_proc(proc: subprocess.Popen) -> tuple[str, str]:
    if proc.poll() is None:
        proc.terminate()
        try:
            return proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            return proc.communicate(timeout=5)
    return proc.communicate(timeout=2)


def _start_server(db_path: Path, port: int) -> tuple[subprocess.Popen, str]:
    env = os.environ.copy()
    env["SHOP_HOST"] = "127.0.0.1"
    env["SHOP_PORT"] = str(port)
    env["SHOP_DB_PATH"] = str(db_path)
    proc = subprocess.Popen(
        [sys.executable, "-m", "server"],
        cwd=str(ckks.ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    base_url = f"http://127.0.0.1:{port}"
    _wait_ready(f"{base_url}/api/info", proc, "Server")
    return proc, base_url


@contextmanager
def _run_client_web_server(server_url: str, client_dir: Path) -> Iterator[httpx.Client]:
    port = _free_port()
    env = os.environ.copy()
    env["CLIENT_SERVER_URL"] = server_url
    env["CLIENT_DATA_DIR"] = str(client_dir)
    env["CLIENT_WEB_HOST"] = "127.0.0.1"
    env["CLIENT_WEB_PORT"] = str(port)
    proc = subprocess.Popen(
        [sys.executable, "-m", "client"],
        cwd=str(ckks.ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    web_url = f"http://127.0.0.1:{port}"
    try:
        _wait_ready(f"{web_url}/local/status", proc, "Client web GUI")
        with httpx.Client(base_url=web_url, timeout=60.0) as http:
            yield http
    finally:
        _stop_proc(proc)


@pytest.mark.parametrize("profile_name", sorted(ckks.load_profiles()))
def test_e2e_full_flow_restart_export_import_and_errors(tmp_path, profile_name):
    db_path = tmp_path / "shop.db"
    client_dir = tmp_path / "client_a"
    port = _free_port()
    server_proc, server_url = _start_server(db_path, port)
    try:
        with _run_client_web_server(server_url, client_dir) as web:
            # Verify GUI HTML serves cleanly from the live process
            assert web.get("/").status_code == 200
            status = web.get("/local/status").json()
            assert status["server_reachable"] is True

            # Full reference flow: keygen -> activate -> topup 100000 -> transact P001 qty=2 KOMBO -> balance -> transactions
            r_gen = web.post("/local/keys/keygen", json={"user_id": "alice", "profile": profile_name})
            assert r_gen.status_code == 200
            assert r_gen.json()["profile"] == profile_name

            r_act = web.post("/local/activate", json={"user_id": "alice"})
            assert r_act.status_code == 200
            assert abs(r_act.json()["balance"]["raw_value"] - 0.0) <= 0.05
            assert r_act.json()["balance"]["is_negative"] is False

            r_top = web.post("/local/topup", json={"amount": 100000, "user_id": "alice"})
            assert r_top.status_code == 200
            assert abs(r_top.json()["balance"]["raw_value"] - 100000.0) <= 0.1

            r_tx = web.post(
                "/local/transact",
                json={
                    "product_id": "P001",
                    "quantity": 2,
                    "discount_code": "KOMBO",
                    "user_id": "alice",
                },
            )
            assert r_tx.status_code == 200
            assert abs(r_tx.json()["bill"]["raw_value"] - 22000.0) <= 0.1
            assert abs(r_tx.json()["balance"]["raw_value"] - 78000.0) <= 0.1
            assert r_tx.json()["balance"]["is_negative"] is False

            r_bal = web.get("/local/balance")
            assert r_bal.status_code == 200
            assert abs(r_bal.json()["balance"]["raw_value"] - 78000.0) <= 0.1

            r_hist = web.get("/local/transactions")
            assert r_hist.status_code == 200
            assert r_hist.json()["count"] == 1
            tx = r_hist.json()["transactions"][0]
            assert tx["metadata"]["recovery_ok"] is True
            assert tx["metadata"]["product_id"] == "P001"
            assert tx["metadata"]["quantity_rounded"] == 2
            assert tx["metadata"]["discount_code"] == "KOMBO"
            assert abs(tx["bill"]["raw_value"] - 22000.0) <= 0.1

            # Negative balance: 78000 - (45000 * 2) = -12000
            r_neg = web.post(
                "/local/transact",
                json={"product_id": "P003", "quantity": 2, "user_id": "alice"},
            )
            assert r_neg.status_code == 200
            assert r_neg.json()["balance"]["is_negative"] is True
            assert abs(r_neg.json()["balance"]["raw_value"] - (-12000.0)) <= 0.2

            raw_entries = web.get("/local/raw-log", params={"user_id": "alice"}).json()["entries"]
            assert any(
                e["operation"] == "transact_balance" and e["is_negative"] is True
                for e in raw_entries
            )

            # Duplicate activate -> 409; local keys stay intact and still decrypt balance
            r_409 = web.post("/local/activate", json={"user_id": "alice"})
            assert r_409.status_code == 409
            r_bal_after = web.get("/local/balance", params={"user_id": "alice"})
            assert r_bal_after.status_code == 200
            assert abs(r_bal_after.json()["balance"]["raw_value"] - (-12000.0)) <= 0.2

            # Unactivated user -> 404
            assert web.post(
                "/local/keys/keygen", json={"user_id": "ghost", "profile": profile_name}
            ).status_code == 200
            r_404 = web.get("/local/balance", params={"user_id": "ghost"})
            assert r_404.status_code == 404

            # Export keys.zip before shutdown
            r_zip = web.post(
                "/local/keys/download",
                json={"user_id": "alice", "target": "keys.zip", "confirm_secret": True},
            )
            assert r_zip.status_code == 200
            exported_zip_b64 = base64.b64encode(r_zip.content).decode("ascii")
    finally:
        _stop_proc(server_proc)

    # Server dead -> client web stays alive and returns 503 cleanly
    with _run_client_web_server(server_url, client_dir) as web_offline:
        st_down = web_offline.get("/local/status")
        assert st_down.status_code == 200
        assert st_down.json()["server_reachable"] is False
        r_503 = web_offline.get("/local/balance", params={"user_id": "alice"})
        assert r_503.status_code == 503
        assert "server tidak dapat dihubungi" in r_503.json()["error"]

    # Restart BOTH server and client processes + import keys.zip into a fresh CLIENT_DATA_DIR
    port2 = _free_port()
    server_proc2, server_url2 = _start_server(db_path, port2)
    try:
        # Existing client dir works after restarting both server and client
        with _run_client_web_server(server_url2, client_dir) as web2:
            r_bal2 = web2.get("/local/balance", params={"user_id": "alice"})
            assert r_bal2.status_code == 200
            assert abs(r_bal2.json()["balance"]["raw_value"] - (-12000.0)) <= 0.2

        # Brand-new client process with empty CLIENT_DATA_DIR imports keys.zip
        new_client_dir = tmp_path / "client_restored"
        with _run_client_web_server(server_url2, new_client_dir) as web_new:
            r_imp = web_new.post(
                "/local/keys/import",
                json={"user_id": "alice", "zip_b64": exported_zip_b64},
            )
            assert r_imp.status_code == 200
            assert r_imp.json()["profile"] == profile_name

            r_restored_bal = web_new.get("/local/balance", params={"user_id": "alice"})
            assert r_restored_bal.status_code == 200
            assert abs(r_restored_bal.json()["balance"]["raw_value"] - (-12000.0)) <= 0.2

            r_restored_txs = web_new.get("/local/transactions", params={"user_id": "alice"})
            assert r_restored_txs.status_code == 200
            assert r_restored_txs.json()["count"] == 2
            assert r_restored_txs.json()["transactions"][0]["metadata"]["product_id"] == "P001"
    finally:
        _stop_proc(server_proc2)


def test_e2e_multi_account_isolation_and_zero_secret_key_leak(tmp_path):
    db_path = tmp_path / "shop_iso.db"
    client_dir = tmp_path / "client_iso"
    server_port = _free_port()
    server_proc, target_url = _start_server(db_path, server_port)

    captured_bodies: list[bytes] = []

    class InterceptProxyHandler(http.server.BaseHTTPRequestHandler):
        def _forward(self):
            length = int(self.headers.get("Content-Length", "0") or "0")
            body = self.rfile.read(length) if length > 0 else b""
            if body:
                captured_bodies.append(body)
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
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:
                    resp_bytes = resp.read()
                    self.send_response(resp.status)
                    self.send_header("Content-Type", resp.headers.get("Content-Type", "application/json"))
                    self.send_header("Content-Length", str(len(resp_bytes)))
                    self.end_headers()
                    self.wfile.write(resp_bytes)
            except urllib.error.HTTPError as err:
                err_bytes = err.read()
                self.send_response(err.code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(err_bytes)))
                self.end_headers()
                self.wfile.write(err_bytes)

        def do_GET(self):
            self._forward()

        def do_POST(self):
            self._forward()

        def log_message(self, format, *args):
            pass

    proxy = http.server.ThreadingHTTPServer(("127.0.0.1", 0), InterceptProxyHandler)
    proxy_url = f"http://127.0.0.1:{proxy.server_address[1]}"
    proxy_thread = threading.Thread(target=proxy.serve_forever, daemon=True)
    proxy_thread.start()

    server_out = ""
    server_err = ""
    try:
        with _run_client_web_server(proxy_url, client_dir) as web:
            # Activate alice (profile A), bob (profile A), charlie (profile B) through capture proxy
            assert web.post("/local/keys/keygen", json={"user_id": "alice", "profile": "A"}).status_code == 200
            assert web.post("/local/activate", json={"user_id": "alice"}).status_code == 200
            assert web.post("/local/topup", json={"amount": 50000, "user_id": "alice"}).status_code == 200
            assert web.post(
                "/local/transact", json={"product_id": "P001", "quantity": 1, "user_id": "alice"}
            ).status_code == 200

            assert web.post("/local/keys/keygen", json={"user_id": "bob", "profile": "A"}).status_code == 200
            assert web.post("/local/activate", json={"user_id": "bob"}).status_code == 200
            assert web.post("/local/topup", json={"amount": 9000, "user_id": "bob"}).status_code == 200

            assert web.post("/local/keys/keygen", json={"user_id": "charlie", "profile": "B"}).status_code == 200
            assert web.post("/local/activate", json={"user_id": "charlie"}).status_code == 200

            # Switch active accounts back and forth
            assert web.post("/local/accounts/use", json={"user_id": "alice"}).status_code == 200
            bal_a = web.get("/local/balance").json()
            alice_bal = bal_a["balance"]["raw_value"]
            alice_ct = bal_a["balance"]["ct_b64"]
            assert abs(alice_bal - 37500.0) <= 0.1

            assert web.post("/local/accounts/use", json={"user_id": "bob"}).status_code == 200
            bal_b = web.get("/local/balance").json()
            assert abs(bal_b["balance"]["raw_value"] - 9000.0) <= 0.1

            acct_list = web.get("/local/accounts").json()
            assert acct_list["active_user_id"] == "bob"

            # Cross-key decryption: bob (same profile A) cannot recover alice's balance
            dec_same = web.post(
                "/local/inspect/decrypt",
                json={"user_id": "bob", "ct_b64": alice_ct, "slots": 3},
            ).json()
            assert dec_same["decrypted"] is True
            assert abs(dec_same["scalar"] - alice_bal) > 1000.0

            # Cross-profile decryption: charlie (profile B) rejects alice's profile A ciphertext
            dec_diff = web.post(
                "/local/inspect/decrypt",
                json={"user_id": "charlie", "ct_b64": alice_ct, "slots": 3},
            ).json()
            assert dec_diff["decrypted"] is False
            assert dec_diff["error"]
    finally:
        proxy.shutdown()
        proxy.server_close()
        server_out, server_err = _stop_proc(server_proc)

    # Zero secret key leak audit across wire payloads, server SQLite DB, and server logs
    conn = sqlite3.connect(str(db_path))
    try:
        acct_rows = conn.execute(
            "SELECT user_id, params, public_key, relin_key, balance_ct FROM accounts"
        ).fetchall()
        tx_rows = conn.execute(
            "SELECT metadata_ct, bill_ct FROM transactions"
        ).fetchall()
    finally:
        conn.close()

    wire_blob = b"\n".join(captured_bodies)
    wire_text = wire_blob.decode("utf-8", errors="ignore")
    server_logs = f"{server_out}\n{server_err}"
    db_blobs = []
    for row in acct_rows:
        db_blobs.extend(col for col in row[1:] if isinstance(col, (bytes, bytearray)))
    for row in tx_rows:
        db_blobs.extend(col for col in row if isinstance(col, (bytes, bytearray)))
    db_joined = b"".join(db_blobs)

    for uid in ("alice", "bob", "charlie"):
        sk_b64 = (client_dir / "keys" / uid / "secret.key").read_text(encoding="utf-8").strip()
        sk_raw = ckks.b64decode(sk_b64)
        sk_sha256 = hashlib.sha256(sk_raw).hexdigest()

        mid_b64 = sk_b64[len(sk_b64) // 3 : len(sk_b64) // 3 + 64]
        mid_raw = sk_raw[len(sk_raw) // 3 : len(sk_raw) // 3 + 64]

        assert sk_b64 not in wire_text
        assert mid_b64 not in wire_text
        assert sk_sha256 not in wire_text
        assert sk_raw not in wire_blob
        assert mid_raw not in wire_blob

        assert sk_b64 not in server_logs
        assert mid_b64 not in server_logs

        assert sk_raw not in db_joined
        assert mid_raw not in db_joined
        assert sk_b64.encode("ascii") not in db_joined
        assert mid_b64.encode("ascii") not in db_joined
