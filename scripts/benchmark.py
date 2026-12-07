"""Benchmark dua profil CKKS: keygen, kripto klien, evaluasi server, end-to-end, ukuran artefak.

Jalankan dari folder utama repositori:

    python -m scripts.benchmark                  # 5 pemanasan + 30 pengulangan, profil A dan B
    python -m scripts.benchmark --repeats 50     # pengulangan lebih banyak
    python -m scripts.benchmark --profiles A     # satu profil saja

Aturan pengukuran (sama untuk kedua profil):
- timer monotonik `time.perf_counter_ns`;
- 5 pengulangan pemanasan dibuang, lalu >= 30 pengulangan dicatat;
- masukan dan urutan operasi identik untuk setiap profil;
- P95 nearest-rank: elemen ke-ceil(0,95 n) dari data terurut (indeks mulai 1).

Hasil:
- testcases/results/benchmark_profil_<P>.json  (ringkasan + data mentah setiap sampel)
- testcases/results/benchmark_ringkasan.md     (tabel untuk laporan)
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import socket
import statistics
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from pathlib import Path

import httpx
import tenseal
import tenseal.sealapi as seal

from client.crypto import CKKSCipher, generate_key_bundle
from common import ckks
from server.evaluator import Evaluator

OUTPUT = ckks.ROOT / "testcases" / "results"
CATALOG = json.loads((ckks.ROOT / "config" / "catalog.json").read_text(encoding="utf-8"))
PRODUCTS = {p["product_id"]: p for p in CATALOG["products"]}
DISCOUNTS = {d["code"]: d for d in CATALOG["discounts"]}

# Masukan tetap untuk semua profil (contoh acuan tugas).
INITIAL_BALANCE = 100000.0
TOPUP_AMOUNT = 50000.0
TX_PRODUCT, TX_QUANTITY, TX_DISCOUNT = "P001", 2.0, "KOMBO"
SEAL_COMPRESSION = {0: "none", 1: "zlib", 2: "zstd"}


# ---------------------------------------------------------------- statistik

def p95(samples: list[float]) -> float:
    ordered = sorted(samples)
    return ordered[math.ceil(0.95 * len(ordered)) - 1]


def summarize(samples_ns: list[int]) -> dict:
    ms = [s / 1e6 for s in samples_ns]
    return {
        "n": len(ms),
        "median_ms": statistics.median(ms),
        "p95_ms": p95(ms),
        "min_ms": min(ms),
        "maks_ms": max(ms),
        "mentah_ms": ms,
    }


def measure(func, warmup: int, repeats: int) -> list[int]:
    for _ in range(warmup):
        func()
    samples = []
    for _ in range(repeats):
        start = time.perf_counter_ns()
        func()
        samples.append(time.perf_counter_ns() - start)
    return samples


# ------------------------------------------------------------- lingkungan

def cpu_name() -> str:
    if sys.platform == "win32":
        try:
            out = subprocess.run(
                ["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_Processor).Name"],
                capture_output=True, text=True, timeout=20,
            ).stdout.strip()
            if out:
                return out
        except (OSError, subprocess.SubprocessError):
            pass
    elif Path("/proc/cpuinfo").exists():
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    return platform.processor() or "tidak diketahui"


def memory_gib() -> float | None:
    if sys.platform == "win32":
        try:
            import ctypes

            class MemoryStatus(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

            status = MemoryStatus()
            status.dwLength = ctypes.sizeof(MemoryStatus)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
            return round(status.ullTotalPhys / 2**30, 1)
        except (OSError, AttributeError):
            return None
    try:
        return round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30, 1)
    except (ValueError, OSError, AttributeError):
        return None


def environment() -> dict:
    return {
        "cpu": cpu_name(),
        "jumlah_core_logis": os.cpu_count(),
        "ram_gib": memory_gib(),
        "os": platform.platform(),
        "bahasa": "Python",
        "runtime": f"{platform.python_implementation()} {platform.python_version()}",
        "tenseal": tenseal.__version__,
        "timer": "time.perf_counter_ns (monotonik)",
        "waktu_mulai": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }


# ---------------------------------------------------------- helper kripto

def encode_encrypt(bundle, value):
    encoder = seal.CKKSEncoder(bundle.context)
    encryptor = seal.Encryptor(bundle.context, bundle.public_key)
    plain = seal.Plaintext()
    encoder.encode(value, bundle.profile.scale, plain)
    ct = seal.Ciphertext()
    encryptor.encrypt(plain, ct)
    return ct


def decrypt_decode(bundle, ct):
    decryptor = seal.Decryptor(bundle.context, bundle.secret_key)
    encoder = seal.CKKSEncoder(bundle.context)
    plain = seal.Plaintext()
    decryptor.decrypt(ct, plain)
    return encoder.decode_double(plain)[0]


def transact_rule():
    price = float(PRODUCTS[TX_PRODUCT]["price"])
    rule = DISCOUNTS[TX_DISCOUNT]
    return price, 1.0 - float(rule["percent"]), float(rule["fixed"])


def metadata_vector():
    return [float(PRODUCTS[TX_PRODUCT]["numeric_id"]), TX_QUANTITY,
            float(DISCOUNTS[TX_DISCOUNT]["numeric_id"])]


def size_entry(binary: bytes) -> dict:
    b64 = ckks.b64encode(binary)
    return {
        "biner_byte": len(binary),
        "biner_kib": round(len(binary) / 1024, 2),
        "base64_byte": len(b64),
        "base64_kib": round(len(b64) / 1024, 2),
        "kompresi_seal": SEAL_COMPRESSION.get(binary[5], f"kode {binary[5]}") if len(binary) > 5 else None,
    }


# ------------------------------------------------------------- bagian uji

def bench_keygen(profile_name, warmup, repeats):
    return summarize(measure(lambda: generate_key_bundle(profile_name), warmup, repeats))


def bench_client_crypto(bundle, warmup, repeats):
    evaluator = Evaluator(bundle.profile, bundle.public_key, bundle.relin_keys)
    price, factor, cut = transact_rule()
    fresh = encode_encrypt(bundle, TOPUP_AMOUNT)
    bill = evaluator.bill(encode_encrypt(bundle, TX_QUANTITY), price, factor, cut)
    fresh_b64 = ckks.b64encode(ckks.to_bytes(fresh))

    return {
        "encode_enkripsi_skalar": summarize(measure(
            lambda: encode_encrypt(bundle, TOPUP_AMOUNT), warmup, repeats)),
        "encode_enkripsi_metadata_3_slot": summarize(measure(
            lambda: encode_encrypt(bundle, metadata_vector()), warmup, repeats)),
        "dekripsi_decode_level_teratas": summarize(measure(
            lambda: decrypt_decode(bundle, fresh), warmup, repeats)),
        "dekripsi_decode_tagihan_level_terbawah": summarize(measure(
            lambda: decrypt_decode(bundle, bill), warmup, repeats)),
        "serialisasi_base64_ciphertext": summarize(measure(
            lambda: ckks.b64encode(ckks.to_bytes(fresh)), warmup, repeats)),
        "base64_deserialisasi_ciphertext": summarize(measure(
            lambda: ckks.load_ciphertext(bundle.context, ckks.b64decode(fresh_b64)), warmup, repeats)),
    }


def bench_server_eval(bundle, warmup, repeats):
    """Evaluasi homomorfik murni: tanpa jaringan, tanpa DB, tanpa (de)serialisasi."""
    price, factor, cut = transact_rule()
    balance = encode_encrypt(bundle, INITIAL_BALANCE)
    amount = encode_encrypt(bundle, TOPUP_AMOUNT)
    quantity = encode_encrypt(bundle, TX_QUANTITY)
    results = {}

    for operation in ("topup", "transact"):
        evaluator = Evaluator(bundle.profile, bundle.public_key, bundle.relin_keys)
        per_op: dict[str, list[int]] = defaultdict(list)
        totals: list[int] = []

        def run():
            if operation == "topup":
                evaluator.topup(balance, amount)
            else:
                evaluator.charge(balance, evaluator.bill(quantity, price, factor, cut))

        for i in range(warmup + repeats):
            evaluator.timings.clear()
            evaluator.trace.clear()
            start = time.perf_counter_ns()
            run()
            elapsed = time.perf_counter_ns() - start
            if i < warmup:
                continue
            totals.append(elapsed)
            # satu sampel per jenis operasi per pengulangan (dijumlah bila operasi muncul >1 kali)
            sums: dict[str, int] = defaultdict(int)
            for name, seconds in evaluator.timings:
                sums[name] += round(seconds * 1e9)
            for name, ns in sums.items():
                per_op[name].append(ns)

        counts = defaultdict(int)
        for name, _ in evaluator.timings:
            counts[name] += 1
        results[operation] = {
            "total_termasuk_enkripsi_konstanta_server": summarize(totals),
            "per_operasi": {name: {**summarize(samples), "kali_per_layanan": counts[name]}
                            for name, samples in per_op.items()},
            "jejak_level_skala": [
                {"tahap": stage, "level": level, "skala_log2": math.log2(scale)}
                for stage, level, scale in evaluator.trace
            ],
        }
    return results


def start_server(db_path: Path) -> tuple[subprocess.Popen, str]:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {**os.environ, "SHOP_HOST": "127.0.0.1", "SHOP_PORT": str(port), "SHOP_DB_PATH": str(db_path)}
    proc = subprocess.Popen([sys.executable, "-m", "server"], env=env, cwd=ckks.ROOT,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError("server berhenti sebelum siap")
        try:
            if httpx.get(f"{url}/api/info", timeout=5).status_code == 200:
                return proc, url
        except httpx.TransportError:
            time.sleep(0.2)
    proc.terminate()
    raise RuntimeError("server tidak siap dalam 60 detik")


def bench_end_to_end(bundle, http: httpx.Client, user_id: str, warmup, repeats):
    """Dari encode+enkripsi di klien, kirim HTTP, evaluasi + simpan di server, sampai dekripsi hasil."""
    activation = {**bundle.public_payload(), "user_id": user_id,
                  "balance_ct": CKKSCipher.encrypt_scalar(bundle, 0.0)}
    http.post("/api/activate", json=activation).raise_for_status()
    http.post("/api/topup", json={"user_id": user_id,
                                  "amount_ct": CKKSCipher.encrypt_scalar(bundle, INITIAL_BALANCE)}
              ).raise_for_status()
    sizes = {}

    def topup():
        amount_ct = CKKSCipher.encrypt_scalar(bundle, TOPUP_AMOUNT)
        response = http.post("/api/topup", json={"user_id": user_id, "amount_ct": amount_ct})
        response.raise_for_status()
        balance_ct = response.json()["balance_ct"]
        CKKSCipher.decrypt_scalar(bundle, balance_ct)
        sizes["topup"] = {"request_json_byte": len(response.request.content),
                          "response_json_byte": len(response.content)}

    def transact():
        body = {"user_id": user_id, "product_id": TX_PRODUCT, "discount_code": TX_DISCOUNT,
                "quantity_ct": CKKSCipher.encrypt_scalar(bundle, TX_QUANTITY),
                "metadata_ct": CKKSCipher.encrypt_vector(bundle, metadata_vector())}
        response = http.post("/api/transact", json=body)
        response.raise_for_status()
        data = response.json()
        CKKSCipher.decrypt_scalar(bundle, data["bill_ct"])
        CKKSCipher.decrypt_scalar(bundle, data["balance_ct"])
        sizes["transact"] = {"request_json_byte": len(response.request.content),
                             "response_json_byte": len(response.content)}

    return {
        "topup": summarize(measure(topup, warmup, repeats)),
        "transact": summarize(measure(transact, warmup, repeats)),
        "ukuran_pesan_http": sizes,
    }


def artifact_sizes(bundle, http: httpx.Client, user_id: str) -> dict:
    params_json = json.dumps(bundle.params_metadata(), indent=2).encode("utf-8")
    balance = http.get("/api/balance", params={"user_id": user_id}).json()["balance_ct"]
    history = http.get("/api/transactions", params={"user_id": user_id}).json()["transactions"]
    last = history[-1]
    return {
        "parameter_seal": size_entry(ckks.b64decode(bundle.params_b64)),
        "params_json_byte": len(params_json),
        "secret_key": size_entry(ckks.to_bytes(bundle.secret_key)),
        "public_key": size_entry(ckks.to_bytes(bundle.public_key)),
        "relin_key": size_entry(ckks.to_bytes(bundle.relin_keys)),
        "ciphertext_segar_skalar (nominal/kuantitas/saldo awal)":
            size_entry(ckks.b64decode(CKKSCipher.encrypt_scalar(bundle, TOPUP_AMOUNT))),
        "ciphertext_metadata_transaksi":
            size_entry(ckks.b64decode(CKKSCipher.encrypt_vector(bundle, metadata_vector()))),
        "ciphertext_tagihan (setelah 2 perkalian)": size_entry(ckks.b64decode(last["bill_ct"])),
        "ciphertext_saldo_tersimpan": size_entry(ckks.b64decode(balance)),
    }


def run_profile(profile_name, warmup, repeats, http: httpx.Client) -> dict:
    print(f"[{profile_name}] keygen ...", flush=True)
    keygen = bench_keygen(profile_name, warmup, repeats)
    bundle = generate_key_bundle(profile_name)
    print(f"[{profile_name}] kripto klien ...", flush=True)
    client_crypto = bench_client_crypto(bundle, warmup, repeats)
    print(f"[{profile_name}] evaluasi server ...", flush=True)
    server_eval = bench_server_eval(bundle, warmup, repeats)
    print(f"[{profile_name}] end-to-end ...", flush=True)
    user_id = f"bench_{profile_name}_{int(time.time())}"
    e2e = bench_end_to_end(bundle, http, user_id, warmup, repeats)
    sizes = artifact_sizes(bundle, http, user_id)
    profile = bundle.profile
    return {
        "profil": profile_name,
        "parameter": {"poly_modulus_degree": profile.poly_modulus_degree,
                      "coeff_mod_bit_sizes": list(profile.coeff_mod_bit_sizes),
                      "total_bit_modulus": sum(profile.coeff_mod_bit_sizes),
                      "scale_bits": profile.scale_bits, "slot_count": profile.slot_count},
        "pengaturan": {"pemanasan": warmup, "pengulangan": repeats,
                       "masukan": {"saldo_awal": INITIAL_BALANCE, "topup": TOPUP_AMOUNT,
                                   "transaksi": [TX_PRODUCT, TX_QUANTITY, TX_DISCOUNT]}},
        "keygen": keygen,
        "kripto_klien": client_crypto,
        "evaluasi_server": server_eval,
        "end_to_end": e2e,
        "ukuran_artefak": sizes,
    }


# ------------------------------------------------------------- ringkasan

def fmt(x: float) -> str:
    return f"{x:.3f}" if x < 10 else f"{x:.2f}" if x < 1000 else f"{x:.0f}"


def markdown(env: dict, results: dict) -> str:
    names = list(results)
    head = "| Metrik | " + " | ".join(f"Profil {n} median (ms) | Profil {n} P95 (ms)" for n in names) + " |"
    sep = "|---|" + "---:|---:|" * len(names)
    lines = [
        "# Ringkasan benchmark",
        "",
        f"- CPU: {env['cpu']} ({env['jumlah_core_logis']} core logis), RAM: {env['ram_gib']} GiB",
        f"- OS: {env['os']}",
        f"- Bahasa/runtime: {env['bahasa']} ({env['runtime']}), TenSEAL {env['tenseal']}",
        f"- Timer: {env['timer']}; pemanasan {results[names[0]]['pengaturan']['pemanasan']}, "
        f"pengulangan {results[names[0]]['pengaturan']['pengulangan']}; P95 nearest-rank",
        f"- Dijalankan: {env['waktu_mulai']}",
        "",
        "| Profil | N | Modulus chain (bit) | Total bit | Δ | Slot |",
        "|---|---:|---|---:|---|---:|",
    ]
    for n in names:
        p = results[n]["parameter"]
        lines.append(f"| {n} | {p['poly_modulus_degree']} | {', '.join(map(str, p['coeff_mod_bit_sizes']))} | "
                     f"{p['total_bit_modulus']} | 2^{p['scale_bits']} | {p['slot_count']} |")

    def row(label, getter):
        cells = []
        for n in names:
            s = getter(results[n])
            cells += [fmt(s["median_ms"]), fmt(s["p95_ms"])]
        return f"| {label} | " + " | ".join(cells) + " |"

    lines += ["", "## Waktu", "", head, sep,
              row("Keygen (parameter, sk, pk, rk)", lambda r: r["keygen"])]
    for key, label in [
        ("encode_enkripsi_skalar", "Klien: encode + enkripsi skalar"),
        ("encode_enkripsi_metadata_3_slot", "Klien: encode + enkripsi metadata"),
        ("dekripsi_decode_level_teratas", "Klien: dekripsi + decode (level teratas)"),
        ("dekripsi_decode_tagihan_level_terbawah", "Klien: dekripsi + decode (tagihan)"),
        ("serialisasi_base64_ciphertext", "Klien: serialisasi + Base64 ciphertext"),
        ("base64_deserialisasi_ciphertext", "Klien: Base64 + muat ciphertext"),
    ]:
        lines.append(row(label, lambda r, k=key: r["kripto_klien"][k]))
    for service in ("topup", "transact"):
        ops = results[names[0]]["evaluasi_server"][service]["per_operasi"]
        for op in ops:
            count = ops[op]["kali_per_layanan"]
            lines.append(row(f"Server {service}: {op} (×{count})",
                             lambda r, s=service, o=op: r["evaluasi_server"][s]["per_operasi"][o]))
        lines.append(row(f"Server {service}: total evaluasi" + (" (termasuk enkripsi p, 1−d, k)" if service == "transact" else ""),
                         lambda r, s=service: r["evaluasi_server"][s]["total_termasuk_enkripsi_konstanta_server"]))
    lines.append(row("End-to-end Topup", lambda r: r["end_to_end"]["topup"]))
    lines.append(row("End-to-end Transact", lambda r: r["end_to_end"]["transact"]))

    lines += ["", "## Ukuran artefak", "",
              "| Artefak | " + " | ".join(f"Profil {n} biner | Profil {n} Base64" for n in names) + " |",
              "|---|" + "---:|---:|" * len(names)]
    for key in results[names[0]]["ukuran_artefak"]:
        if key == "params_json_byte":
            continue
        cells = []
        for n in names:
            e = results[n]["ukuran_artefak"][key]
            cells += [f"{e['biner_byte']} B ({e['biner_kib']} KiB)", f"{e['base64_byte']} B ({e['base64_kib']} KiB)"]
        lines.append(f"| {key} | " + " | ".join(cells) + " |")
    lines.append("| params.json (berkas klien) | " + " | ".join(
        f"{results[n]['ukuran_artefak']['params_json_byte']} B | -" for n in names) + " |")
    lines += ["", "Kompresi serialisasi SEAL: " + ", ".join(
        f"profil {n} = {results[n]['ukuran_artefak']['public_key']['kompresi_seal']}" for n in names) + ".",
              "", "Data mentah setiap sampel ada di `benchmark_profil_<P>.json` (field `mentah_ms`).", ""]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--warmup", type=int, default=5)
    parser.add_argument("--repeats", type=int, default=30)
    parser.add_argument("--profiles", nargs="+", default=sorted(ckks.load_profiles()))
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if args.repeats < 30:
        print("Peringatan: tugas mensyaratkan >= 30 pengulangan.", file=sys.stderr)

    env = environment()
    results = {}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        server, url = start_server(Path(tmp) / "bench.db")
        try:
            with httpx.Client(base_url=url, timeout=120) as http:
                for name in args.profiles:
                    results[name] = run_profile(name, args.warmup, args.repeats, http)
        finally:
            server.terminate()
            server.wait(timeout=10)

    args.output.mkdir(parents=True, exist_ok=True)
    for name, data in results.items():
        (args.output / f"benchmark_profil_{name}.json").write_text(
            json.dumps({"lingkungan": env, **data}, indent=2, ensure_ascii=False), encoding="utf-8")
    summary = markdown(env, results)
    (args.output / "benchmark_ringkasan.md").write_text(summary, encoding="utf-8")
    print(summary)


if __name__ == "__main__":
    main()
