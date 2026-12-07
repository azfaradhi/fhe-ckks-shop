"""Bangkitkan dokumentasi API statis (OpenAPI + Redoc) untuk di-host publik (GitHub Pages).

    python -m scripts.export_openapi

Skema permintaan diambil langsung dari aplikasi FastAPI (`server.app.create_app`), sehingga
selalu sesuai kode. Deskripsi, skema respons, kode status, dan contoh ditambahkan di sini.

Keluaran:
- docs/api/openapi.json
- docs/api/index.html  (Redoc, memuat openapi.json)
"""

from __future__ import annotations

import copy
import json
import tempfile
from pathlib import Path

from common import ckks
from server.app import create_app

OUT_DIR = ckks.ROOT / "docs" / "api"
CT = "XqEQBAMCAAB2pAQAAAAAACi1L/0gdh2BBQ...(Base64 ciphertext SEAL, ±300 KiB pada profil A)"

DESCRIPTION = """
REST API server **Toko Daring FHE CKKS** (Tugas 4 IF4020 Kriptografi 2026/2027).

Saldo, nominal topup, kuantitas, metadata transaksi, dan tagihan hanya dikirim dalam bentuk
**ciphertext CKKS**. Server menghitung tagihan `t = p·q·(1−d) − k` dan memperbarui saldo
langsung pada ciphertext memakai public key dan relinearization key akun. Server tidak pernah
menerima secret key dan tidak mendekripsi.

## Serialisasi data biner

- Parameter, kunci, dan ciphertext diserialisasi dengan `save` bawaan Microsoft SEAL
  (lewat `tenseal.sealapi`, TenSEAL 0.3.18, kompresi zstd), lalu **Base64 standar (RFC 4648)**
  di dalam JSON. Versi format aplikasi: `1`.
- Memuat data memerlukan TenSEAL 0.3.18 (SEAL yang kompatibel) dan profil parameter yang sama.

## Profil CKKS

| Profil | N | Modulus chain (bit) | Δ | Slot |
|---|---|---|---|---|
| A | 8192 | 60, 36, 36, 60 | 2^36 | 4096 |
| B | 16384 | 60, 45, 45, 45, 60 | 2^45 | 8192 |

Pemeriksaan keamanan 128-bit SEAL (`SEC_LEVEL_TYPE.TC128`) selalu aktif.

## Aturan ciphertext masukan

Setiap ciphertext dari klien harus baru dienkripsi (ukuran 2, level teratas) dengan skala tepat
Δ profil akun. Nilai skalar di-*encode* ke semua slot; hasil skalar dibaca dari **slot 0**.

| Ciphertext | Isi slot |
|---|---|
| `balance_ct` (Activate) | 0 |
| `amount_ct` (Topup) | nominal |
| `quantity_ct` (Transact) | kuantitas |
| `metadata_ct` (Transact) | slot 0 = `numeric_id` produk, slot 1 = kuantitas, slot 2 = `numeric_id` diskon (0 = tanpa diskon) |
| `quantity_ct` (Batch) | slot i = kuantitas elemen ke-i, sisanya 0 |

Pemulihan ID di klien: bulatkan ke bilangan bulat terdekat, tolak bila |nilai − bulat| > 0,01.

## Kode status

| Kode | Arti |
|---|---|
| 200 / 201 | Berhasil (201 untuk Activate dan Transact) |
| 400 | JSON, struktur, tipe, Base64, objek biner, parameter, produk, atau kode diskon tidak valid |
| 404 | Akun belum aktif |
| 409 | Activate untuk akun yang sudah aktif |
| 500 | Kegagalan internal; perubahan dibatalkan |

Jika permintaan ditolak, saldo dan riwayat **tidak berubah**. Pada Transact yang berhasil,
saldo baru dan entri riwayat disimpan dalam satu transaksi SQLite (atomik).

## Keterbatasan

- Tidak ada autentikasi; CKKS menjaga kerahasiaan, bukan integritas. Server dapat mengganti
  ciphertext tanpa terdeteksi oleh CKKS.
- Tidak ada request ID atau nomor urut: Topup/Transact yang dikirim ulang (replay) diterapkan lagi.
- Saldo tidak dicek kecukupannya (server tidak bisa membandingkan ciphertext); klien
  mendeteksi saldo negatif setelah dekripsi.
- Rentang nilai profil A sekitar ±8,3 juta; melewati batas ini menghasilkan nilai salah tanpa galat.
""".strip()

ERROR = {"type": "object", "required": ["error"], "properties": {
    "error": {"type": "string", "description": "Pesan galat (bahasa Indonesia)."},
    "details": {"type": "array", "description": "Hanya untuk galat validasi struktur/tipe.",
                "items": {"type": "object", "properties": {
                    "field": {"type": "string"}, "type": {"type": "string"}}}}}}
B64 = {"type": "string", "format": "byte", "description": "Ciphertext SEAL terserialisasi, Base64 standar."}

RESPONSES = {
    "BalanceResponse": {"type": "object", "required": ["user_id", "balance_ct"], "properties": {
        "user_id": {"type": "string"}, "balance_ct": B64}},
    "ActivateResponse": {"type": "object", "required": ["status", "user_id", "profile", "balance_ct"], "properties": {
        "status": {"type": "string", "enum": ["activated"]}, "user_id": {"type": "string"},
        "profile": {"type": "string", "enum": ["A", "B"], "description": "Profil yang cocok dengan `params`."},
        "balance_ct": {**B64, "description": "Ciphertext saldo awal yang disimpan (sama dengan masukan)."}}},
    "TransactResponse": {"type": "object", "required": ["transaction_id", "bill_ct", "balance_ct"], "properties": {
        "transaction_id": {"type": "string", "description": "UUID4 heksadesimal 32 karakter."},
        "bill_ct": {**B64, "description": "Enc(t), t = p·q·(1−d) − k; level lebih rendah setelah 2 perkalian."},
        "balance_ct": {**B64, "description": "Enc(b − t); boleh bernilai negatif."}}},
    "TransactionList": {"type": "object", "required": ["user_id", "transactions"], "properties": {
        "user_id": {"type": "string"},
        "transactions": {"type": "array", "description": "Urut dari transaksi paling lama.", "items": {
            "type": "object", "properties": {
                "transaction_id": {"type": "string"},
                "metadata_ct": {**B64, "description": "Enc([numeric_id produk, kuantitas, numeric_id diskon])."},
                "bill_ct": B64,
                "created_at": {"type": "string", "format": "date-time"}}}}}},
    "BatchBillResponse": {"type": "object", "required": ["user_id", "count", "slot_count", "bill_ct"], "properties": {
        "user_id": {"type": "string"},
        "count": {"type": "integer", "description": "Jumlah elemen (slot terisi)."},
        "slot_count": {"type": "integer", "description": "Kapasitas slot profil akun."},
        "bill_ct": {**B64, "description": "Slot i = tagihan elemen ke-i; slot >= count ≈ 0."}}},
    "Info": {"type": "object", "properties": {
        "library": {"type": "string"}, "library_version": {"type": "string"},
        "format_version": {"type": "integer"},
        "profiles": {"type": "object", "additionalProperties": {"type": "object", "properties": {
            "poly_modulus_degree": {"type": "integer"},
            "coeff_mod_bit_sizes": {"type": "array", "items": {"type": "integer"}},
            "scale_bits": {"type": "integer"}, "slot_count": {"type": "integer"}}}}}},
    "Catalog": {"type": "object", "properties": {
        "products": {"type": "array", "items": {"type": "object", "properties": {
            "product_id": {"type": "string"}, "numeric_id": {"type": "integer"},
            "name": {"type": "string"}, "price": {"type": "number"}}}},
        "discounts": {"type": "array", "items": {"type": "object", "properties": {
            "code": {"type": "string"}, "numeric_id": {"type": "integer"},
            "percent": {"type": "number", "description": "d, mis. 0.1 = 10%"},
            "fixed": {"type": "number", "description": "k, potongan tetap Rupiah"}}}}}},
    "Error": ERROR,
}

FIELD_DOCS = {
    "ActivateRequest": {
        "user_id": "ID akun, `^[A-Za-z0-9_-]{1,64}$`. Boleh terbuka.",
        "params": "`EncryptionParameters` SEAL (Base64); harus sama persis dengan profil A atau B.",
        "public_key": "Public key SEAL (Base64). Disimpan server untuk mengenkripsi p, 1−d, k.",
        "relin_key": "Relinearization key SEAL (Base64). Wajib untuk perkalian ct×ct.",
        "balance_ct": "Enc(0) dari klien, ciphertext segar berskala Δ.",
    },
    "TopupRequest": {"user_id": "ID akun aktif.", "amount_ct": "Enc(nominal topup), ciphertext segar berskala Δ."},
    "TransactRequest": {
        "user_id": "ID akun aktif.",
        "product_id": "ID produk katalog (terbuka), mis. `P001`. Menentukan harga p.",
        "discount_code": "Kode diskon (terbuka) atau `null` untuk tanpa diskon. Menentukan d dan k.",
        "quantity_ct": "Enc(q), kuantitas di semua slot.",
        "metadata_ct": "Enc([numeric_id produk, q, numeric_id diskon]); disimpan apa adanya di riwayat.",
    },
    "BatchBillRequest": {
        "user_id": "ID akun aktif.",
        "items": "Elemen ke-i dipetakan ke slot ke-i. Maksimal `slot_count` elemen.",
        "quantity_ct": "Slot i = kuantitas elemen ke-i, sisanya 0.",
    },
    "BatchItem": {"product_id": "ID produk katalog.", "discount_code": "Kode diskon atau `null`."},
}

ERR_400 = {"error": "Base64 tidak valid"}
ERR_404 = {"error": "akun belum aktif"}


def ref(name):
    return {"$ref": f"#/components/schemas/{name}"}


def response(description, schema, example):
    return {"description": description, "content": {"application/json": {"schema": ref(schema), "example": example}}}


def errors(*codes):
    table = {
        400: response("Masukan tidak valid; tidak ada data yang berubah.", "Error", ERR_400),
        404: response("Akun belum aktif.", "Error", ERR_404),
        409: response("Akun sudah aktif; data lama tidak berubah.", "Error", {"error": "akun sudah aktif"}),
        500: response("Kegagalan internal; perubahan dibatalkan.", "Error",
                      {"error": "profil akun tidak lagi sesuai konfigurasi server"}),
    }
    return {str(c): table[c] for c in codes}


OPERATIONS = {
    ("/api/activate", "post"): {
        "tags": ["Layanan utama"], "summary": "Activate — daftarkan akun dan kunci publik",
        "description": "Menyimpan parameter publik, public key, relinearization key, dan Enc(0) sebagai saldo awal. "
                       "Secret key tidak pernah dikirim. Validasi hanya memastikan objek dapat dimuat dan parameter "
                       "cocok profil; **bukan** bukti bahwa pk, rk, dan ciphertext berasal dari pasangan kunci yang sama.",
        "example": {"user_id": "alice", "params": "XqEQBAEGAABWAAAAAAAAACi1L/0g...", "public_key": "XqEQBAEC...",
                    "relin_key": "XqEQBAEC...", "balance_ct": CT},
        "responses": {"201": response("Akun aktif.", "ActivateResponse",
                                      {"status": "activated", "user_id": "alice", "profile": "A", "balance_ct": CT}),
                      **errors(400, 409)},
    },
    ("/api/balance", "get"): {
        "tags": ["Layanan utama"], "summary": "CheckBalance — ambil ciphertext saldo terkini",
        "description": "Mengembalikan ciphertext saldo apa adanya. Klien mendekripsi slot 0.",
        "responses": {"200": response("Ciphertext saldo.", "BalanceResponse", {"user_id": "alice", "balance_ct": CT}),
                      **errors(400, 404)},
    },
    ("/api/topup", "post"): {
        "tags": ["Layanan utama"], "summary": "Topup — tambahkan nominal terenkripsi ke saldo",
        "description": "`c_b' = c_b ⊕ c_nominal`. Bila level berbeda, `c_nominal` diturunkan (mod switch) ke level "
                       "saldo sebelum penjumlahan. Tidak menambah kedalaman perkalian.",
        "example": {"user_id": "alice", "amount_ct": CT},
        "responses": {"200": response("Saldo setelah topup.", "BalanceResponse", {"user_id": "alice", "balance_ct": CT}),
                      **errors(400, 404, 500)},
    },
    ("/api/transact", "post"): {
        "tags": ["Layanan utama"], "summary": "Transact — hitung tagihan dan kurangi saldo (Algoritma 1)",
        "description": "Server mengenkripsi p, (1−d), k dengan pk akun, lalu `c_u = c_p ⊗ c_q` dan `c_v = c_u ⊗ c_d` "
                       "(masing-masing relinearization + rescale), `c_t = c_v ⊖ c_k`, `c_b' = c_b ⊖ c_t`. "
                       "Saldo baru dan riwayat `(metadata_ct, bill_ct)` disimpan atomik. Saldo tidak dicek "
                       "kecukupannya. Contoh acuan: P001 (12500) × 2 dengan KOMBO (10% + 500) → tagihan 22000.",
        "example": {"user_id": "alice", "product_id": "P001", "discount_code": "KOMBO",
                    "quantity_ct": CT, "metadata_ct": CT},
        "responses": {"201": response("Transaksi tersimpan.", "TransactResponse",
                                      {"transaction_id": "9f0c4a1e5b7d4c2a8e6f1b3d5a7c9e0f", "bill_ct": CT,
                                       "balance_ct": CT}),
                      **errors(400, 404, 500)},
    },
    ("/api/transactions", "get"): {
        "tags": ["Layanan utama"], "summary": "GetTransact — daftar riwayat transaksi terenkripsi",
        "description": "Mengembalikan (ID transaksi, ciphertext metadata, ciphertext tagihan), urut dari yang paling lama.",
        "responses": {"200": response("Riwayat transaksi.", "TransactionList", {
            "user_id": "alice", "transactions": [{"transaction_id": "9f0c4a1e5b7d4c2a8e6f1b3d5a7c9e0f",
                                                  "metadata_ct": CT, "bill_ct": CT,
                                                  "created_at": "2026-12-03T08:15:00.000Z"}]}),
                      **errors(400, 404)},
    },
    ("/api/batch-bill", "post"): {
        "tags": ["Bonus SIMD"], "summary": "Batch tagihan SIMD — banyak tagihan dalam satu ciphertext",
        "description": "Menghitung tagihan untuk setiap slot dengan 2 perkalian ct×ct. **Tidak** mengubah saldo maupun "
                       "riwayat. Padding: slot >= `count` diisi p = 0, (1−d) = 0, k = 0 sehingga hasilnya ≈ 0. "
                       "Lebih dari `slot_count` elemen ditolak 400 tanpa pemecahan otomatis.",
        "example": {"user_id": "alice", "items": [{"product_id": "P001", "discount_code": "KOMBO"},
                                                  {"product_id": "P002", "discount_code": None}],
                    "quantity_ct": CT},
        "responses": {"200": response("Ciphertext tagihan per slot.", "BatchBillResponse",
                                      {"user_id": "alice", "count": 2, "slot_count": 4096, "bill_ct": CT}),
                      **errors(400, 404, 500)},
    },
    ("/api/info", "get"): {
        "tags": ["Informasi"], "summary": "Info pustaka, versi format, dan profil CKKS",
        "responses": {"200": response("Informasi server.", "Info", {
            "library": "TenSEAL", "library_version": "0.3.18", "format_version": 1,
            "profiles": {"A": {"poly_modulus_degree": 8192, "coeff_mod_bit_sizes": [60, 36, 36, 60],
                               "scale_bits": 36, "slot_count": 4096}}})},
    },
    ("/api/catalog", "get"): {
        "tags": ["Informasi"], "summary": "Katalog produk dan aturan diskon (terbuka)",
        "responses": {"200": response("Katalog.", "Catalog", {
            "products": [{"product_id": "P001", "numeric_id": 1, "name": "Kopi Arabika 250g", "price": 12500}],
            "discounts": [{"code": "KOMBO", "numeric_id": 3, "percent": 0.1, "fixed": 500}]})},
    },
}


def build_spec() -> dict:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        spec = copy.deepcopy(create_app(db_path=Path(tmp) / "openapi.db").openapi())
    spec["openapi"] = spec.get("openapi", "3.1.0")
    spec["info"].update({"title": "Toko Daring FHE CKKS — REST API", "description": DESCRIPTION})
    spec["servers"] = [{"url": "http://127.0.0.1:8000", "description": "Server lokal bawaan (`python -m server`)"}]
    spec["tags"] = [{"name": "Layanan utama", "description": "Lima layanan wajib."},
                    {"name": "Bonus SIMD", "description": "Batching beberapa tagihan dalam satu ciphertext."},
                    {"name": "Informasi", "description": "Data terbuka untuk klien."}]
    schemas = spec.setdefault("components", {}).setdefault("schemas", {})
    schemas.update(RESPONSES)
    for model, fields in FIELD_DOCS.items():
        for field, text in fields.items():
            if model in schemas and field in schemas[model].get("properties", {}):
                schemas[model]["properties"][field]["description"] = text
    for name in ("HTTPValidationError", "ValidationError"):
        schemas.pop(name, None)

    for (path, method), doc in OPERATIONS.items():
        op = spec["paths"][path][method]
        op["tags"] = doc["tags"]
        op["summary"] = doc["summary"]
        if "description" in doc:
            op["description"] = doc["description"]
        op["responses"] = doc["responses"]
        if "example" in doc:
            op["requestBody"]["content"]["application/json"]["example"] = doc["example"]
        for param in op.get("parameters", []):
            if param["name"] == "user_id":
                param["description"] = "ID akun aktif, `^[A-Za-z0-9_-]{1,64}$`."
                param["example"] = "alice"
    return spec


HTML = """<!DOCTYPE html>
<html lang="id">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Toko Daring FHE CKKS — Dokumentasi REST API</title>
  <style>body { margin: 0; }</style>
</head>
<body>
  <redoc spec-url="openapi.json" hide-download-button="false" expand-responses="200,201"></redoc>
  <script src="https://cdn.redoc.ly/redoc/v2.1.5/bundles/redoc.standalone.js"></script>
</body>
</html>
"""


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "openapi.json").write_text(json.dumps(build_spec(), indent=2, ensure_ascii=False) + "\n",
                                          encoding="utf-8")
    (OUT_DIR / "index.html").write_text(HTML, encoding="utf-8")
    print(f"Ditulis: {OUT_DIR / 'openapi.json'} dan {OUT_DIR / 'index.html'}")


if __name__ == "__main__":
    main()
