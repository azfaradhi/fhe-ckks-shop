# fhe-ckks-shop

Toko daring sederhana dengan enkripsi homomorfik skema CKKS (Tugas 4 IF4020 Kriptografi 2026/2027). Saldo, nominal, kuantitas, dan tagihan dienkripsi di klien. Server menghitung tagihan dan memperbarui saldo langsung pada ciphertext, tanpa pernah memegang secret key.

**Status:** server, klien + GUI web, pengujian U01–U10, galat, dan benchmark dua profil sudah ada.

- Video demo: <https://youtu.be/mI68KIMkDgc>
- Dokumentasi API: <https://azfaradhi.github.io/fhe-ckks-shop/api/>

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

Jalankan server terlebih dahulu, lalu jalankan klien pada terminal terpisah:

```bash
python -m client
```

Setelah berjalan, buka `http://127.0.0.1:8001/` di browser. Semua berkas kunci disimpan secara lokal di `data/client/keys/<user_id>/` (`params.json`, `secret.key`, `public.key`, dan `relin.key`) dengan `format_version: 1` untuk TenSEAL 0.3.18, sedangkan log dekripsi mentah dicatat ke `data/client/raw_decryptions.jsonl`. Akun yang sedang aktif beserta profilnya ditampilkan pada bagian kanan *header*.

| Variabel lingkungan klien | Bawaan |
|---|---|
| `CLIENT_SERVER_URL` | `http://127.0.0.1:8000` |
| `CLIENT_DATA_DIR` | `data/client` |
| `CLIENT_DEFAULT_PROFILE` | `A` |
| `CLIENT_WEB_HOST` | `127.0.0.1` |
| `CLIENT_WEB_PORT` | `8001` |


Antarmuka GUI terdiri atas lima tab utama berikut:

1. **Accounts & Keys**
   - **Daftar akun**: Daftar akun ditampilkan pada tabel **Accounts** beserta profil, folder keys, status aktivasi, dan status *login*. Klik **Log in** untuk berpindah akun aktif, klik **Validate Keys** untuk memverifikasi kesesuaian `public.key`, `relin.key`, dan `secret.key`, atau klik **Delete** untuk menghapus akun dan kuncinya.
   - **Buat kunci baru**: Isi **User ID**, pilih **Encryption Profile** (`A` atau `B`), lalu klik **Create Keys**. Jika kunci untuk `user_id` tersebut sudah ada, akan diminta konfirmasi untuk overwrite dan kunci lama di-backup otomatis sebelum ditimpa.
   - **Ekspor dan pemulihan kunci**: Pada bagian **Export Keys**, kunci untuk akun yang sedang *logged in* dapat diunduh sebagai arsip `.zip` (**Download All (.zip)**) atau per berkas (`params.json`, `public.key`, `relin.key`, `secret.key`), atau ditampilkan teksnya melalui **View Public Keys** dan **View Secret Key**. Untuk memindahkan kunci dari perangkat lain, isi **User ID** pada bagian **Import Keys**, pilih sumber (**Four Files**, **.zip Archive**, atau **Paste Text**), lalu klik **Import Keys**.
2. **Activate**
   - Isi atau pilih **User ID** dan pilih **Encryption Profile**, lalu klik **Activate**. Jika kunci belum ada, pasangan kunci baru akan dibuat otomatis terlebih dahulu. Parameter publik, `public.key`, `relin.key`, dan saldo awal `0` terenkripsi dikirim ke server, sedangkan `secret.key` tetap disimpan di klien.
3. **Balance & Top Up**
   - Klik **Check Balance** pada kartu **Current Balance** agar `balance_ct` diambil dari server dan didekripsi secara lokal.
   - Pada kartu **Top Up Balance**, isi **Amount** (pemisah ribuan `.` diformat otomatis dan koma `,` dipakai untuk desimal), lalu klik **Top Up**. Potongan Base64 `amount_ct` dan `balance_ct` terbaru ditampilkan berdampingan dengan hasil dekripsinya.
4. **Shop**
   - Pilih **Product**, isi **Quantity**, pilih **Promo Code** (opsional), lalu klik **Place Order**. Pada transaksi ini, `quantity_ct` dan `metadata_ct` dikirim ke server, lalu `quantity_ct`, `metadata_ct`, `bill_ct`, dan `balance_ct` ditampilkan beserta hasil dekripsinya. Jika saldo setelah transaksi bernilai negatif, peringatan saldo negatif ditampilkan pada hasil transaksi.
5. **History**
   - Klik **Load History** agar daftar transaksi terenkripsi diambil dari server. Nilai `metadata_ct` (produk, kuantitas, dan promo) serta `bill_ct` untuk setiap transaksi didekripsi secara lokal.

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

Akun belum aktif dibalas 404, masukan tidak valid 400, aktivasi ulang 409. Rincian field, format serialisasi, dan keterbatasan ada di [docs/API.md](docs/API.md). Dokumentasi API publik: <https://azfaradhi.github.io/fhe-ckks-shop/api/> (dibangkitkan dengan `python -m scripts.export_openapi`).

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
python -m scripts.run_tests           # semua tes + ringkasan U01–U10
python -m scripts.run_tests --all     # + galat, benchmark, SIMD
python -m pytest tests/test_u07_depth.py
python -m scripts.error_analysis      # galat, 6 rangkaian per profil
python -m scripts.benchmark           # benchmark dua profil (5 pemanasan + 30 pengulangan)
python -m scripts.compare_simd        # perbandingan SIMD vs satu per satu
```

| Berkas | Isi |
|---|---|
| `tests/test_u01_u06.py` | U01–U06 |
| `tests/test_api.py` | alur utama, dua pengguna, atomisitas, restart server, konkurensi |
| `tests/test_u07_depth.py` | U07 |
| `tests/test_u08_invalid.py` | U08 |
| `tests/test_u09_wrong_relin.py` | U09 |
| `tests/test_u10_inactive.py` | U10 |
| `tests/test_simd.py` | SIMD batching |

Ringkasan ada di `testcases/RINGKASAN_PENGUJIAN.md`. Hasil tersimpan di `testcases/results/`. Menjalankan tes akan **menimpa** berkas hasil, dan angkanya sedikit berbeda karena enkripsi bersifat acak.

`tests/sim_client.py` adalah klien tiruan khusus pengujian, bukan klien aplikasi.

## Struktur folder

```
common/     konteks CKKS dan serialisasi (dipakai klien dan server)
server/     REST API, evaluasi homomorfik, database
config/     profil parameter dan katalog
tests/      pengujian
client/     klien lokal dan GUI web
scripts/    runner tes, galat, benchmark, SIMD, ekspor OpenAPI
testcases/  hasil pengujian
docs/       kontrak API
```
