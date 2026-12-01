# Kontrak REST API — Toko Daring FHE CKKS

Base URL bawaan: `http://127.0.0.1:8000`. Semua badan permintaan dan respons berupa JSON.

## Menjalankan server

Perlu Python 3.11.

```bash
py -3.11 -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt
.venv/Scripts/python -m server          # server
.venv/Scripts/python -m pytest          # tes (U07–U10, layanan, SIMD)
.venv/Scripts/python -m scripts.compare_simd
```

| Variabel lingkungan | Bawaan |
|---|---|
| `SHOP_HOST` / `SHOP_PORT` | `127.0.0.1` / `8000` |
| `SHOP_DB_PATH` | `data/shop.db` |
| `SHOP_CATALOG_FILE` | `config/catalog.json` |
| `CKKS_PROFILES_FILE` | `config/ckks_profiles.json` |

Dokumentasi interaktif bawaan FastAPI tersedia di `/docs`.

## Aturan data biner

- Objek diserialisasi dengan `save` bawaan Microsoft SEAL 4.3 (lewat `tenseal.sealapi`, TenSEAL 0.3.18), lalu Base64 standar (RFC 4648). Versi format aplikasi: `1`.
- Memuat data memerlukan TenSEAL 0.3.18 (atau SEAL yang kompatibel dengan format 4.3) dan profil parameter yang sama.
- Klien memakai fungsi yang sama dengan server: `common/ckks.py` (`to_bytes`, `load_ciphertext`, `b64encode`, `b64decode`, `encryption_parameters`, `seal_context`).
- `to_bytes` dan `load` memakai berkas sementara. Jika klien memakainya untuk secret key, berkas itu sempat ada di direktori temp perangkat klien.

## Aturan ciphertext masukan

Setiap ciphertext dari klien **harus**: baru dienkripsi (ukuran 2, level teratas), berskala persis Δ = 2^`scale_bits` profil akun.

| Ciphertext | Isi slot |
|---|---|
| `balance_ct` (Activate) | 0 di semua slot |
| `amount_ct` | nominal di semua slot (`encode(skalar, ...)`) |
| `quantity_ct` (Transact) | kuantitas di semua slot |
| `metadata_ct` | slot 0 = `numeric_id` produk, slot 1 = kuantitas, slot 2 = `numeric_id` diskon (0 = tanpa diskon) |
| `quantity_ct` (Batch) | slot i = kuantitas elemen ke-i, sisanya 0 |

Hasil skalar (saldo, tagihan) dibaca dari **slot 0**.

Pemulihan ID: bulatkan ke integer terdekat dan tolak bila |nilai − bulat| > 0,01. Pemetaan string ↔ `numeric_id` diambil dari `/api/catalog`.

## Kode status

| Kode | Arti |
|---|---|
| 200 / 201 | Berhasil (201 untuk Activate dan Transact) |
| 400 | JSON, struktur, tipe, Base64, objek biner, parameter, produk, atau kode diskon tidak valid; POST tanpa `Content-Length` atau lebih dari 32 MiB |
| 404 | Akun belum aktif |
| 409 | Activate untuk akun yang sudah aktif |
| 500 | Kegagalan internal; perubahan dibatalkan |

Badan galat: `{"error": "..."}`; galat validasi menambahkan `details: [{"field", "type"}]`.
Jika permintaan ditolak, saldo dan riwayat tidak berubah.

`user_id`: string `^[A-Za-z0-9_-]{1,64}$`. Field tak dikenal ditolak.

## Layanan

### POST `/api/activate` → 201

| Field | Tipe | Keterangan |
|---|---|---|
| `user_id` | string | |
| `params` | string Base64 | `EncryptionParameters`; harus sama persis dengan salah satu profil |
| `public_key` | string Base64 | |
| `relin_key` | string Base64 | |
| `balance_ct` | string Base64 | Enc(0) |

```json
{"status": "activated", "user_id": "alice", "profile": "A", "balance_ct": "XqEQBAMC..."}
```

### GET `/api/balance?user_id=alice` → 200

```json
{"user_id": "alice", "balance_ct": "XqEQ..."}
```

### POST `/api/topup` → 200

Permintaan: `{"user_id": "alice", "amount_ct": "XqEQ..."}`
Respons: `{"user_id": "alice", "balance_ct": "XqEQ..."}`

### POST `/api/transact` → 201

| Field | Tipe | Keterangan |
|---|---|---|
| `user_id` | string | |
| `product_id` | string | terbuka, mis. `"P001"` |
| `discount_code` | string atau null | terbuka; null/tidak ada = tanpa diskon |
| `quantity_ct` | string Base64 | |
| `metadata_ct` | string Base64 | |

```json
{"transaction_id": "9f0c...32 hex", "bill_ct": "XqEQ...", "balance_ct": "XqEQ..."}
```

Tabel 2.4 spesifikasi menulis masukan Transact sebagai "ciphertext nominal pengisian saldo". Kontrak ini menafsirkannya sebagai kesalahan ketik (lihat Bagian 2.4: kuantitas dan metadata terenkripsi).

### GET `/api/transactions?user_id=alice` → 200

```json
{"user_id": "alice", "transactions": [
  {"transaction_id": "9f0c...", "metadata_ct": "XqEQ...", "bill_ct": "XqEQ...", "created_at": "2026-12-01T03:00:00.000Z"}
]}
```

Urutan: dari transaksi paling lama.

### POST `/api/batch-bill` → 200 (bonus SIMD)

Menghitung banyak tagihan dalam satu ciphertext. **Tidak** mengubah saldo maupun riwayat.

| Field | Tipe | Keterangan |
|---|---|---|
| `user_id` | string | semua elemen memakai kunci akun ini |
| `items` | array objek `{product_id, discount_code}` | minimal 1; elemen ke-i ↔ slot ke-i |
| `quantity_ct` | string Base64 | slot i = kuantitas elemen ke-i |

Respons: `{"user_id": "...", "count": 8, "slot_count": 4096, "bill_ct": "..."}`

- Kapasitas = `slot_count` (4096 untuk profil A, 8192 untuk profil B). Lebih dari itu → 400, tanpa pemecahan otomatis.
- Padding: slot ke-`count` dan seterusnya diisi p = 0, (1 − d) = 0, k = 0, sehingga hasilnya ≈ 0. Klien hanya membaca `count` slot pertama.
- Server tidak dapat memeriksa jumlah slot terisi di `quantity_ct`.

### GET `/api/info` dan `/api/catalog`

Informasi pustaka, versi, dan profil; serta daftar produk (`product_id`, `numeric_id`, `name`, `price`) dan diskon (`code`, `numeric_id`, `percent`, `fixed`).

## Keterbatasan

- Tidak ada autentikasi: siapa pun yang tahu `user_id` dapat memanggil layanan atas akun itu.
- Server tidak dapat memastikan saldo awal benar-benar nol, atau `metadata_ct` konsisten dengan `product_id`, `discount_code`, dan `quantity_ct`.
- Tidak ada request ID: permintaan Topup/Transact yang dikirim ulang akan diterapkan lagi.
- Rentang nilai: |nilai| harus di bawah sekitar 2^(60 − Δbit − 1) pada level terendah. Profil A: sekitar 8,3 juta. Melewati batas ini menghasilkan nilai salah **tanpa galat**. Profil B berhenti di level yang lebih tinggi sehingga batasnya jauh lebih besar.
