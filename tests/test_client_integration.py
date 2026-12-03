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
import urllib.request
from pathlib import Path

import httpx
import pytest

from common import ckks


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_for_server(base_url: str, proc: subprocess.Popen, timeout: float = 15.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            out, err = proc.communicate(timeout=2)
            raise RuntimeError(f"Server exited early ({proc.returncode}): {out}\n{err}")
        try:
            with httpx.Client(timeout=1.0) as client:
                resp = client.get(f"{base_url}/api/info")
                if resp.status_code == 200:
                    return
        except httpx.RequestError:
            pass
        time.sleep(0.15)
    raise RuntimeError(f"Server did not become ready at {base_url} within {timeout}s")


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
    _wait_for_server(base_url, proc)
    return proc, base_url


def _stop_server(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


def _run_cli(
    base_url: str,
    data_dir: Path,
    *args: str,
    expect_ok: bool = True,
    stdin_text: str | None = None,
) -> tuple[int, dict]:
    cmd = [
        sys.executable,
        "-m",
        "client",
        "--server-url",
        base_url,
        "--data-dir",
        str(data_dir),
        *args,
    ]
    res = subprocess.run(
        cmd,
        cwd=str(ckks.ROOT),
        input=stdin_text,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert res.stdout.strip(), f"CLI produced empty stdout; stderr={res.stderr}"
    payload = json.loads(res.stdout)
    if expect_ok:
        assert res.returncode == 0, f"CLI failed ({res.returncode}): {payload} | stderr={res.stderr}"
        assert payload["ok"] is True
    else:
        assert res.returncode != 0
        assert payload["ok"] is False
    return res.returncode, payload


@pytest.mark.parametrize("profile_name", sorted(ckks.load_profiles()))
def test_e2e_full_flow_restart_export_import_and_errors(tmp_path, profile_name):
    db_path = tmp_path / "shop.db"
    client_dir = tmp_path / "client_a"
    port = _free_port()
    proc, base_url = _start_server(db_path, port)
    try:
        # 1. Full reference flow: keygen -> activate -> topup 100000 -> transact P001 qty=2 KOMBO -> balance -> transactions
        _, res = _run_cli(base_url, client_dir, "keygen", "--user", "alice", "--profile", profile_name)
        assert res["data"]["profile"] == profile_name

        _, res = _run_cli(base_url, client_dir, "activate", "--user", "alice")
        assert abs(res["data"]["balance"]["raw_value"] - 0.0) <= 0.05
        assert res["data"]["balance"]["is_negative"] is False

        _, res = _run_cli(base_url, client_dir, "topup", "--amount", "100000", "--user", "alice")
        assert abs(res["data"]["balance"]["raw_value"] - 100000.0) <= 0.1

        _, res = _run_cli(
            base_url,
            client_dir,
            "transact",
            "--product",
            "P001",
            "--qty",
            "2",
            "--discount",
            "KOMBO",
            "--user",
            "alice",
        )
        assert abs(res["data"]["bill"]["raw_value"] - 22000.0) <= 0.1
        assert abs(res["data"]["balance"]["raw_value"] - 78000.0) <= 0.1
        assert res["data"]["balance"]["is_negative"] is False

        _, res = _run_cli(base_url, client_dir, "balance")
        assert abs(res["data"]["balance"]["raw_value"] - 78000.0) <= 0.1

        _, res = _run_cli(base_url, client_dir, "transactions")
        assert res["data"]["count"] == 1
        tx = res["data"]["transactions"][0]
        assert tx["metadata"]["recovery_ok"] is True
        assert tx["metadata"]["product_id"] == "P001"
        assert tx["metadata"]["quantity_rounded"] == 2
        assert tx["metadata"]["discount_code"] == "KOMBO"
        assert abs(tx["bill"]["raw_value"] - 22000.0) <= 0.1

        # Negative balance & raw log verification
        _, res = _run_cli(
            base_url,
            client_dir,
            "transact",
            "--product",
            "P003",
            "--qty",
            "2",
            "--user",
            "alice",
        )
        # 78000 - (45000 * 2) = -12000
        assert res["data"]["balance"]["is_negative"] is True
        assert abs(res["data"]["balance"]["raw_value"] - (-12000.0)) <= 0.2

        raw_log_path = client_dir / "raw_decryptions.jsonl"
        raw_lines = [json.loads(line) for line in raw_log_path.read_text(encoding="utf-8").splitlines() if line]
        assert any(entry["operation"] == "transact_balance" and entry["is_negative"] is True for entry in raw_lines)

        # Duplicate activate -> 409; local keys stay intact and still decrypt balance
        _, err_409 = _run_cli(base_url, client_dir, "activate", "--user", "alice", expect_ok=False)
        assert err_409["code"] == "HTTP_409"
        _, res = _run_cli(base_url, client_dir, "balance", "--user", "alice")
        assert abs(res["data"]["balance"]["raw_value"] - (-12000.0)) <= 0.2

        # Unactivated user -> 404
        _run_cli(base_url, client_dir, "keygen", "--user", "ghost", "--profile", profile_name)
        _, err_404 = _run_cli(base_url, client_dir, "balance", "--user", "ghost", expect_ok=False)
        assert err_404["code"] == "HTTP_404"
    finally:
        _stop_server(proc)

    # 2. Server dead -> clean connection error without crash
    _, err_conn = _run_cli(base_url, client_dir, "balance", "--user", "alice", expect_ok=False)
    assert err_conn["code"] == "SERVER_UNREACHABLE"
    assert "server tidak dapat dihubungi" in err_conn["error"]

    # 3. Restart server & new client process + export/import keys into a fresh CLIENT_DATA_DIR
    port2 = _free_port()
    proc2, base_url2 = _start_server(db_path, port2)
    try:
        # Existing client dir still works after server restart
        _, res = _run_cli(base_url2, client_dir, "balance", "--user", "alice")
        assert abs(res["data"]["balance"]["raw_value"] - (-12000.0)) <= 0.2

        export_dir = tmp_path / "exported_keys"
        _, exp_res = _run_cli(
            base_url2, client_dir, "export-keys", "--user", "alice", "--out-dir", str(export_dir)
        )
        secret_content = (client_dir / "keys" / "alice" / "secret.key").read_text(encoding="utf-8")
        assert secret_content not in json.dumps(exp_res)

        new_client_dir = tmp_path / "client_restored"
        _run_cli(
            base_url2,
            new_client_dir,
            "import-keys",
            "--user",
            "alice",
            "--in-dir",
            str(export_dir),
        )
        _, res_restored_bal = _run_cli(base_url2, new_client_dir, "balance", "--user", "alice")
        assert abs(res_restored_bal["data"]["balance"]["raw_value"] - (-12000.0)) <= 0.2
        _, res_restored_txs = _run_cli(base_url2, new_client_dir, "transactions", "--user", "alice")
        assert res_restored_txs["data"]["count"] == 2
        assert res_restored_txs["data"]["transactions"][0]["metadata"]["product_id"] == "P001"
    finally:
        _stop_server(proc2)


def test_e2e_multi_account_isolation_and_zero_secret_key_leak(tmp_path):
    db_path = tmp_path / "shop_iso.db"
    client_dir = tmp_path / "client_iso"
    server_port = _free_port()
    proc, target_url = _start_server(db_path, server_port)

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

    try:
        # Activate alice (profile A), bob (profile A), charlie (profile B) through proxy
        _run_cli(proxy_url, client_dir, "keygen", "--user", "alice", "--profile", "A")
        _run_cli(proxy_url, client_dir, "activate", "--user", "alice")
        _run_cli(proxy_url, client_dir, "topup", "--amount", "50000", "--user", "alice")
        _run_cli(proxy_url, client_dir, "transact", "--product", "P001", "--qty", "1", "--user", "alice")

        _run_cli(proxy_url, client_dir, "keygen", "--user", "bob", "--profile", "A")
        _run_cli(proxy_url, client_dir, "activate", "--user", "bob")
        _run_cli(proxy_url, client_dir, "topup", "--amount", "9000", "--user", "bob")

        _run_cli(proxy_url, client_dir, "keygen", "--user", "charlie", "--profile", "B")
        _run_cli(proxy_url, client_dir, "activate", "--user", "charlie")

        # Switch active accounts back and forth
        _run_cli(proxy_url, client_dir, "use", "--user", "alice")
        _, bal_a = _run_cli(proxy_url, client_dir, "balance")
        alice_bal = bal_a["data"]["balance"]["raw_value"]
        alice_ct = bal_a["data"]["balance"]["ct_b64"]
        assert abs(alice_bal - 37500.0) <= 0.1

        _run_cli(proxy_url, client_dir, "use", "--user", "bob")
        _, bal_b = _run_cli(proxy_url, client_dir, "balance")
        assert abs(bal_b["data"]["balance"]["raw_value"] - 9000.0) <= 0.1

        _, acct_list = _run_cli(proxy_url, client_dir, "accounts")
        assert acct_list["data"]["active_user_id"] == "bob"

        # Cross-key decryption: bob (same profile A) cannot recover alice's balance
        _, dec_same = _run_cli(
            proxy_url,
            client_dir,
            "decrypt-ct",
            "--user",
            "bob",
            "--ct",
            "-",
            stdin_text=alice_ct,
        )
        assert dec_same["data"]["decrypted"] is True
        assert abs(dec_same["data"]["scalar"] - alice_bal) > 1000.0

        # Cross-profile decryption: charlie (profile B) rejects alice's profile A ciphertext
        _, dec_diff = _run_cli(
            proxy_url,
            client_dir,
            "decrypt-ct",
            "--user",
            "charlie",
            "--ct",
            "-",
            stdin_text=alice_ct,
        )
        assert dec_diff["data"]["decrypted"] is False
        assert dec_diff["data"]["error"]

        # Zero secret key leak audit across wire payloads and server SQLite DB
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

            # Check full Base64, middle 64-char Base64 slice, full raw bytes, middle 64-byte raw slice, and hash
            mid_b64 = sk_b64[len(sk_b64) // 3 : len(sk_b64) // 3 + 64]
            mid_raw = sk_raw[len(sk_raw) // 3 : len(sk_raw) // 3 + 64]

            assert sk_b64 not in wire_text
            assert mid_b64 not in wire_text
            assert sk_sha256 not in wire_text
            assert sk_raw not in wire_blob
            assert mid_raw not in wire_blob

            assert sk_raw not in db_joined
            assert mid_raw not in db_joined
            assert sk_b64.encode("ascii") not in db_joined
            assert mid_b64.encode("ascii") not in db_joined
    finally:
        proxy.shutdown()
        proxy.server_close()
        _stop_server(proc)
