# fhe-ckks-shop

Toko daring sederhana dengan enkripsi homomorfik skema CKKS (Tugas 4 IF4020 Kriptografi 2026/2027). Saldo, nominal, kuantitas, dan tagihan dienkripsi di klien. Server menghitung tagihan dan memperbarui saldo langsung pada ciphertext, tanpa pernah memegang secret key.

**Status:** server dan pengujian sisi server sudah ada. Klien dan GUI web belum ada di repositori ini.

## Tech stack

| Bagian | Teknologi |
|---|---|
| Bahasa | Python 3.11 |
| CKKS | [TenSEAL](https://github.com/OpenMined/TenSEAL) 0.3.18 (antarmuka `tenseal.sealapi` ke [Microsoft SEAL](https://github.com/microsoft/SEAL)) |
| REST API | FastAPI, Uvicorn |
| Penyimpanan | SQLite |
| Pengujian | pytest, httpx |

Versi dependensi lengkap ada di [requirements.txt](requirements.txt).

## Menyiapkan virtual environment

Virtual environment (venv) adalah folder `.venv/` berisi Python dan pustaka khusus proyek ini, terpisah dari instalasi Python di komputer. Folder ini tidak ikut di-commit, jadi setiap anggota membuatnya sendiri satu kali.

Gunakan **Python 3.11**. Versi lain belum diuji.

Jalankan semua perintah dari folder utama repositori.

### Windows (PowerShell)

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Jika aktivasi ditolak karena *running scripts is disabled*, izinkan untuk jendela terminal itu saja:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned
```

### Windows (Command Prompt)

```bat
py -3.11 -m venv .venv
.venv\Scripts\activate.bat
python -m pip install -r requirements.txt
```

### Windows (Git Bash)

```bash
py -3.11 -m venv .venv
source .venv/Scripts/activate
python -m pip install -r requirements.txt
```

### Linux / macOS (belum diuji)

```bash
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

### Pemakaian sehari-hari

- Setelah aktif, terminal menampilkan `(.venv)` di awal baris.
- Aktifkan lagi setiap membuka terminal baru. Instalasi pustaka tidak perlu diulang kecuali `requirements.txt` berubah.
- Keluar dari venv dengan `deactivate`.
- Di VS Code: `Ctrl+Shift+P` → *Python: Select Interpreter* → pilih Python di `.venv`.
- Jika muncul `ModuleNotFoundError`, biasanya venv belum aktif. Periksa dengan `python -c "import sys; print(sys.prefix)"`; hasilnya harus berakhir dengan `.venv`.
- Jika venv rusak atau folder proyek dipindahkan, hapus `.venv` lalu buat ulang.

## Menjalankan server

```bash
python -m server
```

Server berjalan di `http://127.0.0.1:8000`. Dokumentasi interaktif ada di `/docs`. Database dibuat otomatis di `data/shop.db`; hapus folder `data/` untuk mengulang dari kosong.

| Variabel lingkungan | Bawaan |
|---|---|
| `SHOP_HOST` | `127.0.0.1` |
| `SHOP_PORT` | `8000` |
| `SHOP_DB_PATH` | `data/shop.db` |
| `SHOP_CATALOG_FILE` | `config/catalog.json` |
| `CKKS_PROFILES_FILE` | `config/ckks_profiles.json` |

## Penggunaan GUI

Belum tersedia.

GUI dibuat menggunakan template dari `https://github.com/rampstackco/swiss-style-theme`.

## Kontrak REST API

| Layanan | Metode dan path |
|---|---|
| Activate | `POST /api/activate` |
| CheckBalance | `GET /api/balance?user_id=` |
| Topup | `POST /api/topup` |
| Transact | `POST /api/transact` |
| GetTransact | `GET /api/transactions?user_id=` |
| Batch tagihan (SIMD) | `POST /api/batch-bill` |
| Info dan katalog | `GET /api/info`, `GET /api/catalog` |

Akun belum aktif dibalas 404, masukan tidak valid 400, aktivasi ulang 409. Rincian field, format serialisasi, dan keterbatasan ada di [docs/API.md](docs/API.md).

## Konfigurasi CKKS

Diatur di [config/ckks_profiles.json](config/ckks_profiles.json). Pemeriksaan keamanan 128-bit SEAL selalu aktif.

| Profil | N | Bit modulus chain | Δ | Perkalian beruntun |
|---|---|---|---|---|
| A | 8192 | 60, 36, 36, 60 | 2^36 | 2 |
| B | 16384 | 60, 45, 45, 45, 60 | 2^45 | 3 |

Pada profil A, nilai dengan besar di atas sekitar 8,3 juta menghasilkan angka salah tanpa pesan galat.

Katalog dan aturan diskon ada di [config/catalog.json](config/catalog.json). Skema database ada di [server/schema.sql](server/schema.sql).

## Mengulang pengujian

Dengan venv aktif (server tidak perlu dijalankan terpisah):

```bash
python -m pytest                      # semua tes
python -m pytest tests/test_u07_depth.py
python -m scripts.compare_simd        # perbandingan SIMD vs satu per satu
```

| Berkas | Isi |
|---|---|
| `tests/test_api.py` | alur utama, dua pengguna, atomisitas, restart server, konkurensi |
| `tests/test_u07_depth.py` | U07 |
| `tests/test_u08_invalid.py` | U08 |
| `tests/test_u09_wrong_relin.py` | U09 |
| `tests/test_u10_inactive.py` | U10 |
| `tests/test_simd.py` | SIMD batching |

U01–U06 dan benchmark dua profil belum tersedia.

Hasil tersimpan di `testcases/results/`. Menjalankan tes akan **menimpa** berkas hasil, dan angkanya sedikit berbeda karena enkripsi bersifat acak.

`tests/sim_client.py` adalah klien tiruan khusus pengujian, bukan klien aplikasi.

## Struktur folder

```
common/     konteks CKKS dan serialisasi (dipakai klien dan server)
server/     REST API, evaluasi homomorfik, database
config/     profil parameter dan katalog
tests/      pengujian
scripts/    pengukuran SIMD
testcases/  hasil pengujian
docs/       kontrak API
```
