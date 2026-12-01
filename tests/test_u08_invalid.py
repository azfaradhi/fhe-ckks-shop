import random

import tenseal.sealapi as seal

from common import ckks
from tests.conftest import PRODUCTS, TOLERANCE
from tests.sim_client import SimClient
from tests.test_api import snapshot


def invalid_cases(me):
    good = me.enc64(5.0)
    raw = ckks.b64decode(good)
    transact = me.transact_body("alice", PRODUCTS["P001"], 1)
    other = "A" if me.profile.name != "A" else "B"

    def topup(amount_ct, **extra):
        return "/api/topup", {"user_id": "alice", "amount_ct": amount_ct, **extra}

    low_level = me.encrypt(5.0)
    seal.Evaluator(me.context).mod_switch_to_next_inplace(low_level)

    return [
        ("JSON rusak", "/api/topup", b'{"user_id": "alice",'),
        ("bukan objek JSON", "/api/topup", b'[1, 2, 3]'),
        ("field hilang", "/api/topup", {"user_id": "alice"}),
        ("field tambahan", *topup(good, amount=5)),
        ("tipe angka untuk ciphertext", *topup(12345)),
        ("tipe angka untuk user_id", "/api/topup", {"user_id": 1, "amount_ct": good}),
        ("Base64 tidak valid", *topup("!!bukan-base64!!")),
        ("string kosong", *topup("")),
        ("byte acak", *topup(ckks.b64encode(random.Random(1).randbytes(300)))),
        ("ciphertext terpotong", *topup(ckks.b64encode(raw[: len(raw) // 2]))),
        ("byte tambahan di ekor", *topup(ckks.b64encode(raw + b"xx"))),
        ("ciphertext profil lain", *topup(SimClient(other).enc64(5.0))),
        ("ciphertext level lebih rendah", *topup(ckks.b64encode(ckks.to_bytes(low_level)))),
        ("public key sebagai ciphertext", *topup(ckks.b64encode(ckks.to_bytes(me.public_key)))),
        ("quantity_ct rusak", "/api/transact", {**transact, "quantity_ct": "AAAA"}),
        ("metadata_ct rusak", "/api/transact", {**transact, "metadata_ct": "AAAA"}),
        ("relin_key rusak", "/api/activate", {**me.activation_body("carol"), "relin_key": "AAAA"}),
        ("public_key rusak", "/api/activate", {**me.activation_body("carol"), "public_key": "AAAA"}),
    ]


def test_u08_invalid_payloads(http, db_path, profile, record):
    me = SimClient(profile)
    me.activate(http, "alice")
    me.topup(http, "alice", 1000)
    before = snapshot(db_path)

    results = []
    for name, url, body in invalid_cases(me):
        if isinstance(body, bytes):
            response = http.post(url, content=body, headers={"content-type": "application/json"})
        else:
            response = http.post(url, json=body)
        results.append({"kasus": name, "endpoint": url, "status": response.status_code,
                        "pesan": response.json().get("error"), "data_berubah": snapshot(db_path) != before})

    record("U08", profile, {"saldo_awal": 1000, "kasus": [r["kasus"] for r in results]},
           ["kirim tiap muatan tidak valid", "bandingkan isi tabel saldo dan riwayat sebelum dan sesudah"],
           {"status": 400, "data_berubah": False}, results)

    assert [r for r in results if r["status"] != 400 or r["data_berubah"]] == []


def test_u08_modified_but_loadable_ciphertext(http, profile, record):
    me = SimClient(profile)
    rng = random.Random(2026)
    raw = ckks.to_bytes(me.encrypt(1000.0))
    attempts = []
    for i in range(20):
        position = rng.randrange(len(raw) // 4, len(raw) - 8)
        altered = raw[:position] + bytes([raw[position] ^ 0x01]) + raw[position + 1:]
        user = f"user{i}"
        me.activate(http, user)
        response = http.post("/api/topup", json={"user_id": user, "amount_ct": ckks.b64encode(altered)})
        entry = {"posisi_byte": position, "status": response.status_code}
        if response.status_code == 200:
            value = me.decrypt(response.json()["balance_ct"])
            entry.update(dekripsi=value, sesuai_acuan=abs(value - 1000.0) <= TOLERANCE)
        attempts.append(entry)

    evaluator = seal.Evaluator(me.context)
    tampered = me.encrypt(1000.0)
    evaluator.add_inplace(tampered, me.encrypt(999000.0))
    tampered_value = me.decrypt(tampered)

    record("U08_modifikasi", profile, {"nominal": 1000, "jumlah_percobaan": len(attempts)},
           ["balik 1 bit pada ciphertext terserialisasi lalu kirim ke Topup",
            "tambahkan Enc(999000) ke ciphertext dengan public key saja"],
           {"catatan": "perubahan yang masih dapat dimuat tidak harus ditolak"},
           {"percobaan_bit": attempts,
            "diterima": sum(a["status"] == 200 for a in attempts),
            "ditolak": sum(a["status"] == 400 for a in attempts),
            "manipulasi_aljabar": {"dekripsi": tampered_value, "terdeteksi": False}})

    assert {a["status"] for a in attempts} <= {200, 400}
    assert any(a["status"] == 200 and not a["sesuai_acuan"] for a in attempts)
    assert abs(tampered_value - 1_000_000) < 1
