import json
import math
import os
import socket
import statistics
import subprocess
import sys
import tempfile
import time

import httpx

from common import ckks
from server.evaluator import Evaluator
from tests.conftest import DISCOUNTS, PRODUCTS
from tests.sim_client import SimClient
from tests.test_simd import ITEMS

WARMUP, REPEATS = 5, 30
OUTPUT = ckks.ROOT / "testcases" / "results"


def p95(samples):
    return sorted(samples)[math.ceil(0.95 * len(samples)) - 1]


def summary(samples):
    return {"median_ms": statistics.median(samples) * 1000, "p95_ms": p95(samples) * 1000,
            "mentah_ms": [s * 1000 for s in samples]}


def measure(func):
    for _ in range(WARMUP):
        func()
    samples = []
    for _ in range(REPEATS):
        start = time.perf_counter()
        func()
        samples.append(time.perf_counter() - start)
    return samples


def rules(items):
    result = []
    for product_id, _, code in items:
        rule = DISCOUNTS.get(code, {"percent": 0, "fixed": 0})
        result.append((PRODUCTS[product_id]["price"], 1.0 - rule["percent"], float(rule["fixed"])))
    return [list(column) for column in zip(*result)]


def end_to_end(http, me, items):
    body = {"user_id": "bench",
            "items": [{"product_id": p, "discount_code": c} for p, _, c in items],
            "quantity_ct": me.enc64([float(q) for _, q, _ in items])}
    response = http.post("/api/batch-bill", json=body)
    response.raise_for_status()
    bill = response.json()["bill_ct"]
    me.decrypt_slots(bill)[: len(items)]
    return {"request_biner": len(ckks.b64decode(body["quantity_ct"])), "request_base64": len(body["quantity_ct"]),
            "response_biner": len(ckks.b64decode(bill)), "response_base64": len(bill)}


def run_profile(http, name):
    me = SimClient(name)
    http.post("/api/activate", json=me.activation_body("bench" )).raise_for_status()
    result = {}
    for count in (2, 8):
        items = ITEMS[:count]
        evaluator = Evaluator(me.profile, me.public_key, me.relin_keys)
        batch_q = me.encrypt([float(q) for _, q, _ in items])
        single_q = [me.encrypt(float(q)) for _, q, _ in items]
        columns = rules(items)

        def eval_batch():
            evaluator.bill(batch_q, *columns)

        def eval_single():
            for i, q in enumerate(single_q):
                evaluator.bill(q, columns[0][i], columns[1][i], columns[2][i])

        sizes_single = [end_to_end(http, me, [item]) for item in items]
        result[str(count)] = {
            "batch": {"evaluasi": summary(measure(eval_batch)),
                      "end_to_end": summary(measure(lambda: end_to_end(http, me, items))),
                      "ukuran_byte": end_to_end(http, me, items)},
            "satu_per_satu": {"evaluasi": summary(measure(eval_single)),
                              "end_to_end": summary(measure(
                                  lambda: [end_to_end(http, me, [item]) for item in items])),
                              "ukuran_byte": {k: sum(s[k] for s in sizes_single) for k in sizes_single[0]}},
        }
    return result


def main():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        env = {**os.environ, "SHOP_PORT": str(port), "SHOP_DB_PATH": os.path.join(tmp, "bench.db")}
        server = subprocess.Popen([sys.executable, "-m", "server"], env=env, cwd=ckks.ROOT,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            results = {}
            for name in sorted(ckks.load_profiles()):
                with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=60) as http:
                    for _ in range(100):
                        try:
                            http.get("/api/info")
                            break
                        except httpx.TransportError:
                            time.sleep(0.1)
                    results[name] = run_profile(Renamed(http, name), name)
        finally:
            server.terminate()
            server.wait()
    OUTPUT.mkdir(parents=True, exist_ok=True)
    (OUTPUT / "SIMD_perbandingan.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    for name, by_count in results.items():
        for count, ways in by_count.items():
            for way, r in ways.items():
                print(f"profil {name} n={count} {way:14s} eval {r['evaluasi']['median_ms']:8.1f} ms"
                      f" (p95 {r['evaluasi']['p95_ms']:8.1f})  e2e {r['end_to_end']['median_ms']:8.1f} ms"
                      f" (p95 {r['end_to_end']['p95_ms']:8.1f})  ukuran {r['ukuran_byte']}")


class Renamed:

    def __init__(self, http, profile_name):
        self.http, self.user = http, f"bench_{profile_name}"

    def post(self, url, json):
        return self.http.post(url, json={**json, "user_id": self.user})


if __name__ == "__main__":
    main()
