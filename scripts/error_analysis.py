"""Pengujian galat aproksimasi CKKS: >= 5 rangkaian transaksi berurutan per profil.

Jalankan dari folder utama repositori:

    python -m scripts.error_analysis
    python -m scripts.error_analysis --profiles A

Setiap rangkaian memakai akun baru (saldo awal Enc(0)) dan dijalankan lewat REST API server
(JSON + Base64 + SQLite, dalam proses yang sama memakai TestClient), dengan enkripsi dan
dekripsi memakai modul klien (`client.crypto`). Hasil dekripsi dicatat **sebelum dibulatkan**
pada setiap perubahan saldo, lalu dibandingkan dengan acuan `decimal.Decimal` (presisi 50 digit).

Batas galat ditetapkan SEBELUM pengujian (lihat BATAS_E_ABS di bawah).

Hasil:
- testcases/results/galat_profil_<P>.json  (semua langkah, nilai mentah, level dan skala)
- testcases/results/galat_profil_<P>.csv   (satu baris per perubahan saldo)
- testcases/results/galat_ringkasan.md     (tabel untuk laporan)
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import platform
import sys
import tempfile
import time
from decimal import Decimal, getcontext
from pathlib import Path

import tenseal
from fastapi.testclient import TestClient

from client.crypto import CKKSCipher, generate_key_bundle
from common import ckks
from server.app import create_app

getcontext().prec = 50

# Batas galat yang dapat diterima, ditetapkan sebelum pengujian:
# |y - ŷ| <= 0,05 Rupiah untuk setiap saldo dan tagihan. Nilai ini sama dengan TOLERANCE pada
# tests/conftest.py, jauh di bawah 0,5 sehingga pembulatan ke Rupiah terdekat selalu benar,
# dan cukup longgar untuk akumulasi galat >= 20 operasi pada Δ = 2^36.
BATAS_E_ABS = Decimal("0.05")

OUTPUT = ckks.ROOT / "testcases" / "results"
CATALOG = json.loads((ckks.ROOT / "config" / "catalog.json").read_text(encoding="utf-8"))
PRODUCTS = {p["product_id"]: p for p in CATALOG["products"]}
DISCOUNTS = {d["code"]: d for d in CATALOG["discounts"]}


def topup(amount: str):
    return ("topup", amount)


def beli(product_id: str, quantity: int, discount: str | None = None):
    return ("transact", product_id, quantity, discount)


SEQUENCES = [
    ("R1", "Contoh acuan tugas lalu campuran",
     [topup("100000"), beli("P001", 2, "KOMBO"), topup("2500.75"), beli("P002", 3), beli("P004", 1, "HEMAT10")]),
    ("R2", "Topup desimal dan harga desimal",
     [topup("12500.75"), topup("12500.75"), topup("0.25"), beli("P004", 2, "POTONG500"),
      topup("999.99"), beli("P004", 3, "SUPER25")]),
    ("R3", "Transaksi tanpa diskon",
     [topup("500000"), beli("P003", 4), beli("P001", 1), beli("P002", 10), topup("1000"), beli("P004", 2)]),
    ("R4", "Semua jenis diskon (persentase, tetap, kombinasi)",
     [topup("300000"), beli("P001", 2, "HEMAT10"), beli("P002", 5, "POTONG500"), beli("P003", 1, "KOMBO"),
      beli("P004", 4, "SUPER25"), topup("99.99")]),
    ("R5", "Saldo negatif lalu dipulihkan",
     [topup("50000"), beli("P003", 2), topup("45000"), beli("P002", 1, "KOMBO"), beli("P001", 1)]),
    ("R6", "Rangkaian panjang 20 operasi",
     [op for _ in range(5) for op in (topup("10000.5"), beli("P001", 1, "SUPER25"), beli("P002", 2),
                                       beli("P004", 1, "KOMBO"))]),
]


def reference_bill(product_id: str, quantity: int, discount: str | None) -> Decimal:
    price = Decimal(str(PRODUCTS[product_id]["price"]))
    total = price * Decimal(quantity)
    if discount is None:
        return total
    rule = DISCOUNTS[discount]
    return total * (Decimal(1) - Decimal(str(rule["percent"]))) - Decimal(str(rule["fixed"]))


def errors(reference: Decimal, raw: float) -> dict:
    e_abs = abs(reference - Decimal(repr(raw)))
    return {
        "acuan": str(reference),
        "mentah": raw,
        "e_abs": float(e_abs),
        "e_rel": "tidak terdefinisi" if reference == 0 else float(e_abs / abs(reference)),
        "dalam_batas": e_abs <= BATAS_E_ABS,
        "pembulatan_2_desimal_cocok": Decimal(repr(raw)).quantize(Decimal("0.01")) == reference.quantize(Decimal("0.01")),
    }


def ct_state(bundle, ct_b64: str) -> dict:
    ct = ckks.load_ciphertext(bundle.context, ckks.b64decode(ct_b64))
    return {"level": ckks.level_of(bundle.context, ct), "skala_log2": math.log2(ct.scale)}


def run_sequence(http: TestClient, profile_name: str, code: str, title: str, ops: list) -> dict:
    bundle = generate_key_bundle(profile_name)
    user_id = f"galat_{profile_name}_{code}_{int(time.time() * 1000)}"
    activation = {**bundle.public_payload(), "user_id": user_id,
                  "balance_ct": CKKSCipher.encrypt_scalar(bundle, 0.0)}
    response = http.post("/api/activate", json=activation)
    response.raise_for_status()
    balance_ct = response.json()["balance_ct"]

    balance_ref = Decimal(0)
    steps = [{"langkah": 0, "operasi": "activate", "masukan": "Enc(0)",
              "saldo": errors(balance_ref, CKKSCipher.decrypt_scalar(bundle, balance_ct)),
              "ciphertext_saldo": ct_state(bundle, balance_ct)}]
    expected_history = []

    for index, op in enumerate(ops, start=1):
        if op[0] == "topup":
            amount = Decimal(op[1])
            response = http.post("/api/topup", json={
                "user_id": user_id, "amount_ct": CKKSCipher.encrypt_scalar(bundle, float(amount))})
            response.raise_for_status()
            balance_ct = response.json()["balance_ct"]
            balance_ref += amount
            step = {"langkah": index, "operasi": "topup", "masukan": op[1]}
        else:
            _, product_id, quantity, discount = op
            metadata = [float(PRODUCTS[product_id]["numeric_id"]), float(quantity),
                        float(DISCOUNTS[discount]["numeric_id"]) if discount else 0.0]
            response = http.post("/api/transact", json={
                "user_id": user_id, "product_id": product_id, "discount_code": discount,
                "quantity_ct": CKKSCipher.encrypt_scalar(bundle, float(quantity)),
                "metadata_ct": CKKSCipher.encrypt_vector(bundle, metadata)})
            response.raise_for_status()
            data = response.json()
            balance_ct = data["balance_ct"]
            bill_ref = reference_bill(product_id, quantity, discount)
            balance_ref -= bill_ref
            expected_history.append((data["transaction_id"], product_id, quantity, discount, bill_ref))
            step = {"langkah": index, "operasi": "transact",
                    "masukan": f"{product_id} x{quantity} {discount or 'tanpa diskon'}",
                    "tagihan": errors(bill_ref, CKKSCipher.decrypt_scalar(bundle, data["bill_ct"])),
                    "ciphertext_tagihan": ct_state(bundle, data["bill_ct"])}
        step["saldo"] = errors(balance_ref, CKKSCipher.decrypt_scalar(bundle, balance_ct))
        step["ciphertext_saldo"] = ct_state(bundle, balance_ct)
        steps.append(step)

    # Riwayat (GetTransact): tagihan tersimpan dan metadata harus pulih sesuai urutan transaksi.
    history = http.get("/api/transactions", params={"user_id": user_id}).json()["transactions"]
    history_check = []
    for row, (tx_id, product_id, quantity, discount, bill_ref) in zip(history, expected_history):
        meta = CKKSCipher.recover_metadata(bundle, row["metadata_ct"], CATALOG)
        history_check.append({
            "transaction_id_cocok": row["transaction_id"] == tx_id,
            "tagihan": errors(bill_ref, CKKSCipher.decrypt_scalar(bundle, row["bill_ct"])),
            "metadata_mentah": meta["raw_slots"],
            "metadata_pulih": meta["recovery_ok"] and meta["product_id"] == product_id
            and meta["quantity_rounded"] == quantity and meta["discount_code"] == discount,
        })

    balance_errors = [s["saldo"]["e_abs"] for s in steps]
    return {
        "kode": code,
        "judul": title,
        "user_id": user_id,
        "jumlah_operasi": len(ops),
        "jumlah_topup": sum(1 for op in ops if op[0] == "topup"),
        "jumlah_transaksi_tanpa_diskon": sum(1 for op in ops if op[0] == "transact" and op[3] is None),
        "jumlah_transaksi_diskon": sum(1 for op in ops if op[0] == "transact" and op[3] is not None),
        "langkah": steps,
        "riwayat": {"jumlah": len(history), "diharapkan": len(expected_history), "pemeriksaan": history_check},
        "ringkasan": {
            "e_abs_saldo_maks": max(balance_errors),
            "e_abs_saldo_akhir": balance_errors[-1],
            "e_abs_tagihan_maks": max((s["tagihan"]["e_abs"] for s in steps if "tagihan" in s), default=None),
            "semua_dalam_batas": all(s["saldo"]["dalam_batas"] and s.get("tagihan", {"dalam_batas": True})["dalam_batas"]
                                     for s in steps) and all(h["tagihan"]["dalam_batas"] for h in history_check),
            "riwayat_lengkap_dan_pulih": len(history) == len(expected_history)
            and all(h["metadata_pulih"] and h["transaction_id_cocok"] for h in history_check),
        },
    }


def write_csv(path: Path, sequences: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["rangkaian", "langkah", "operasi", "masukan", "jenis_nilai", "acuan", "mentah",
                         "e_abs", "e_rel", "dalam_batas", "level", "skala_log2"])
        for seq in sequences:
            for step in seq["langkah"]:
                for kind in ("tagihan", "saldo"):
                    if kind not in step:
                        continue
                    e = step[kind]
                    state = step[f"ciphertext_{kind}"]
                    writer.writerow([seq["kode"], step["langkah"], step["operasi"], step["masukan"], kind,
                                     e["acuan"], repr(e["mentah"]), f"{e['e_abs']:.6e}",
                                     e["e_rel"] if isinstance(e["e_rel"], str) else f"{e['e_rel']:.6e}",
                                     e["dalam_batas"], state["level"], f"{state['skala_log2']:.6f}"])


def markdown(results: dict) -> str:
    lines = ["# Ringkasan pengujian galat", "",
             f"Batas galat (ditetapkan sebelum pengujian): e_abs ≤ {BATAS_E_ABS} Rupiah per saldo dan tagihan.",
             "Acuan: `decimal.Decimal` presisi 50 digit. Nilai dekripsi dicatat sebelum dibulatkan.",
             "e_rel tidak terdefinisi bila acuan = 0 (saldo awal).", ""]
    for name, data in results.items():
        lines += [f"## Profil {name}", "",
                  "| Rangkaian | Operasi (topup / tanpa diskon / diskon) | e_abs saldo maks | e_abs saldo akhir "
                  "| e_abs tagihan maks | Riwayat pulih | Dalam batas |",
                  "|---|---|---:|---:|---:|---|---|"]
        for seq in data["rangkaian"]:
            s = seq["ringkasan"]
            lines.append(
                f"| {seq['kode']}: {seq['judul']} | {seq['jumlah_operasi']} "
                f"({seq['jumlah_topup']} / {seq['jumlah_transaksi_tanpa_diskon']} / {seq['jumlah_transaksi_diskon']}) "
                f"| {s['e_abs_saldo_maks']:.3e} | {s['e_abs_saldo_akhir']:.3e} | "
                f"{s['e_abs_tagihan_maks']:.3e} | {'ya' if s['riwayat_lengkap_dan_pulih'] else 'TIDAK'} | "
                f"{'ya' if s['semua_dalam_batas'] else 'TIDAK'} |")
        lines += ["", "Rincian setiap perubahan saldo:", "",
                  "| Rangkaian | Langkah | Operasi | Acuan saldo | Dekripsi mentah | e_abs | e_rel | Level |",
                  "|---|---:|---|---:|---:|---:|---:|---:|"]
        for seq in data["rangkaian"]:
            for step in seq["langkah"]:
                e = step["saldo"]
                e_rel = e["e_rel"] if isinstance(e["e_rel"], str) else f"{e['e_rel']:.3e}"
                lines.append(f"| {seq['kode']} | {step['langkah']} | {step['operasi']} {step['masukan']} | "
                             f"{e['acuan']} | {e['mentah']!r} | {e['e_abs']:.3e} | {e_rel} | "
                             f"{step['ciphertext_saldo']['level']} |")
        lines.append("")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--profiles", nargs="+", default=sorted(ckks.load_profiles()))
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args.output.mkdir(parents=True, exist_ok=True)

    env = {"python": platform.python_version(), "tenseal": tenseal.__version__, "os": platform.platform(),
           "waktu": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    results = {}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        with TestClient(create_app(db_path=Path(tmp) / "galat.db")) as http:
            for name in args.profiles:
                sequences = []
                for code, title, ops in SEQUENCES:
                    print(f"[{name}] {code} ({len(ops)} operasi) ...", flush=True)
                    sequences.append(run_sequence(http, name, code, title, ops))
                results[name] = {"profil": name, "lingkungan": env, "batas_e_abs": str(BATAS_E_ABS),
                                 "rangkaian": sequences}
                (args.output / f"galat_profil_{name}.json").write_text(
                    json.dumps(results[name], indent=2, ensure_ascii=False, default=str), encoding="utf-8")
                write_csv(args.output / f"galat_profil_{name}.csv", sequences)

    summary = markdown(results)
    (args.output / "galat_ringkasan.md").write_text(summary, encoding="utf-8")
    failed = [f"{n}/{s['kode']}" for n, d in results.items() for s in d["rangkaian"]
              if not (s["ringkasan"]["semua_dalam_batas"] and s["ringkasan"]["riwayat_lengkap_dan_pulih"])]
    print(f"Selesai. Hasil di {args.output}.")
    print("Semua rangkaian dalam batas." if not failed else f"Melewati batas: {', '.join(failed)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
