# Ringkasan pengujian U01–U10

Dibangkitkan oleh `python -m scripts.run_tests` pada 2026-12-07 20:47:10 +0700.
Total tes pytest: 66 lulus, 0 gagal, 0 dilewati.

| ID | Skenario | Profil A | Profil B | Berkas hasil |
|---|---|---|---|---|
| U01 | Aktivasi dengan enkripsi nol, lalu CheckBalance mendekati nol | lulus | lulus | [U01_profil_A.json](results/U01_profil_A.json), [U01_profil_B.json](results/U01_profil_B.json) |
| U02 | Restart klien dan server, impor kunci lama, saldo dan riwayat tetap terdekripsi | lulus | lulus | [U02_profil_A.json](results/U02_profil_A.json), [U02_profil_B.json](results/U02_profil_B.json) |
| U03 | Dua akun dengan kunci berbeda; kunci akun 2 tidak memulihkan ciphertext akun 1 | lulus | lulus | [U03_profil_A.json](results/U03_profil_A.json), [U03_profil_B.json](results/U03_profil_B.json) |
| U04 | Topup berulang (bulat dan desimal) dibandingkan penjumlahan acuan | lulus | lulus | [U04_profil_A.json](results/U04_profil_A.json), [U04_profil_B.json](results/U04_profil_B.json) |
| U05 | Diskon persentase, potongan tetap, dan kombinasi; tagihan, saldo, riwayat | lulus | lulus | [U05_profil_A.json](results/U05_profil_A.json), [U05_profil_B.json](results/U05_profil_B.json) |
| U06 | Tagihan melebihi saldo; server tetap mengurangi, klien mendeteksi saldo negatif | lulus | lulus | [U06_profil_A.json](results/U06_profil_A.json), [U06_profil_B.json](results/U06_profil_B.json) |
| U07 | Perkalian beruntun melewati kapasitas; level dan skala tiap tahap | lulus | lulus | [U07_profil_A.json](results/U07_profil_A.json), [U07_profil_B.json](results/U07_profil_B.json) |
| U08 | JSON/tipe salah, Base64 tidak valid, biner gagal dimuat (400 tanpa mengubah data); ciphertext termodifikasi yang masih bisa dimuat | lulus | lulus | [U08_profil_A.json](results/U08_profil_A.json), [U08_profil_B.json](results/U08_profil_B.json), [U08_modifikasi_profil_A.json](results/U08_modifikasi_profil_A.json), [U08_modifikasi_profil_B.json](results/U08_modifikasi_profil_B.json) |
| U09 | Relinearization key dari pasangan kunci lain | lulus | lulus | [U09_profil_A.json](results/U09_profil_A.json), [U09_profil_B.json](results/U09_profil_B.json) |
| U10 | CheckBalance/Topup/Transact untuk akun belum aktif | lulus | lulus | [U10_profil_A.json](results/U10_profil_A.json), [U10_profil_B.json](results/U10_profil_B.json) |

Kolom status berasal dari pytest (asersi terhadap hasil yang diharapkan dan toleransi).
Rincian di bawah dikutip dari berkas hasil; teks panjang dipotong, versi lengkap ada di berkasnya.

## U01 — Aktivasi dengan enkripsi nol, lalu CheckBalance mendekati nol

### U01_profil_A

- **Masukan:** `{"user_id": "alice", "profil": "A", "saldo_awal": 0}`
- **Langkah:** ["jalankan proses server dan proses klien web secara terpisah", "aktivasi akun alice dengan enkripsi saldo awal nol (POST /local/activate)", "panggil CheckBalance (GET /local/balance) dan dekripsi saldo di klien"]
- **Hasil diharapkan:** `{"toleransi": 0.05, "saldo_mendekati_nol": true, "is_negative": false}`
- **Hasil aktual:** `{"activate_status": "activated", "activate_raw_value": 1.6260688521293225e-08, "raw_value": 1.6260688521293225e-08, "is_negative": false, "galat": {"acuan_decimal": "0", "raw_value": 1.6260688521293225e-08, "e_abs": 1.6260688521293225e-08, "e_rel": "tidak terdefinisi"}}`
- **Lingkungan:** `{"python": "3.11.3", "tenseal": "0.3.18", "os": "Windows-10-10.0.26300-SP0"}`
- **Contoh JSON (ciphertext dipotong):** ada di field `contoh_json` berkas hasil.

### U01_profil_B

- **Masukan:** `{"user_id": "alice", "profil": "B", "saldo_awal": 0}`
- **Langkah:** ["jalankan proses server dan proses klien web secara terpisah", "aktivasi akun alice dengan enkripsi saldo awal nol (POST /local/activate)", "panggil CheckBalance (GET /local/balance) dan dekripsi saldo di klien"]
- **Hasil diharapkan:** `{"toleransi": 0.05, "saldo_mendekati_nol": true, "is_negative": false}`
- **Hasil aktual:** `{"activate_status": "activated", "activate_raw_value": -1.2408587553104475e-11, "raw_value": -1.2408587553104475e-11, "is_negative": false, "galat": {"acuan_decimal": "0", "raw_value": -1.2408587553104475e-11, "e_abs": 1.2408587553104475e-11, "e_rel": "tidak terdefinisi"}}`
- **Lingkungan:** `{"python": "3.11.3", "tenseal": "0.3.18", "os": "Windows-10-10.0.26300-SP0"}`
- **Contoh JSON (ciphertext dipotong):** ada di field `contoh_json` berkas hasil.

## U02 — Restart klien dan server, impor kunci lama, saldo dan riwayat tetap terdekripsi

### U02_profil_A

- **Masukan:** `{"user_id": "alice", "topup": 100000, "transaksi": {"product_id": "P001", "quantity": 2, "discount_code": "KOMBO"}}`
- **Langkah:** ["aktifkan alice, topup 100000, dan beli P001 qty 2 dengan KOMBO", "ekspor 4 berkas kunci sebagai keys.zip (POST /local/keys/download)", "hentikan server dan klien, lalu jalankan ulang keduanya dengan CLIENT_DATA_DIR baru", "impor kunci lama tanpa keygen baru (POST /local/keys/import)", "panggil CheckBalance dan GetTransact untuk memverifikasi dekripsi tetap berhasil"]
- **Hasil diharapkan:** `{"saldo_acuan": "78000.0", "tagihan_acuan": "22000.0", "jumlah_riwayat": 1, "metadata_pulih": {"product_id": "P001", "quantity_rounded": 2, "discount_code": "KOMBO"}, "toleransi": 0.05}`
- **Hasil aktual:** `{"sebelum_restart_raw_balance": 77999.99948863516, "raw_value": 77999.99948863516, "galat_saldo": {"acuan_decimal": "78000.0", "raw_value": 77999.99948863516, "e_abs": 0.00051136484, "e_rel": 6.555959487179488e-09}, "riwayat_count": 1, "riwayat_bill_raw_value": 22000.000511366597, "galat_tagihan": {"acuan_decimal": "22000.0", "raw_value": 22000.000511366597, "e_abs": 0.000511366597, "e_rel": 2.3243936227272726e-08}, "riwayat_metadata": {"recovery_ok": true, "product_id": "P001", "quantity_rounded": 2, "discount_code": "KOMBO", "raw_slots": [0.99999999360794, 1.999999997706587, 2.999999992614949]}}`
- **Lingkungan:** `{"python": "3.11.3", "tenseal": "0.3.18", "os": "Windows-10-10.0.26300-SP0"}`
- **Contoh JSON (ciphertext dipotong):** ada di field `contoh_json` berkas hasil.

### U02_profil_B

- **Masukan:** `{"user_id": "alice", "topup": 100000, "transaksi": {"product_id": "P001", "quantity": 2, "discount_code": "KOMBO"}}`
- **Langkah:** ["aktifkan alice, topup 100000, dan beli P001 qty 2 dengan KOMBO", "ekspor 4 berkas kunci sebagai keys.zip (POST /local/keys/download)", "hentikan server dan klien, lalu jalankan ulang keduanya dengan CLIENT_DATA_DIR baru", "impor kunci lama tanpa keygen baru (POST /local/keys/import)", "panggil CheckBalance dan GetTransact untuk memverifikasi dekripsi tetap berhasil"]
- **Hasil diharapkan:** `{"saldo_acuan": "78000.0", "tagihan_acuan": "22000.0", "jumlah_riwayat": 1, "metadata_pulih": {"product_id": "P001", "quantity_rounded": 2, "discount_code": "KOMBO"}, "toleransi": 0.05}`
- **Hasil aktual:** `{"sebelum_restart_raw_balance": 77999.9999996605, "raw_value": 77999.9999996605, "galat_saldo": {"acuan_decimal": "78000.0", "raw_value": 77999.9999996605, "e_abs": 3.395e-07, "e_rel": 4.3525641025641025e-12}, "riwayat_count": 1, "riwayat_bill_raw_value": 22000.000000339292, "galat_tagihan": {"acuan_decimal": "22000.0", "raw_value": 22000.000000339292, "e_abs": 3.39292e-07, "e_rel": 1.5422363636363636e-11}, "riwayat_metadata": {"recovery_ok": true, "product_id": "P001", "quantity_rounded": 2, "discount_code": "KOMBO", "raw_slots": [0.9999999999626479, 2.000000000126924, 2.9999999999930944]}}`
- **Lingkungan:** `{"python": "3.11.3", "tenseal": "0.3.18", "os": "Windows-10-10.0.26300-SP0"}`
- **Contoh JSON (ciphertext dipotong):** ada di field `contoh_json` berkas hasil.

## U03 — Dua akun dengan kunci berbeda; kunci akun 2 tidak memulihkan ciphertext akun 1

### U03_profil_A

- **Masukan:** `{"akun": [{"user_id": "alice", "topup": 50000}, {"user_id": "bob", "topup": 9000}]}`
- **Langkah:** ["aktifkan dua akun berbeda kunci (alice dan bob) pada profil yang sama", "topup alice 50000 dan bob 9000 lalu cek saldo masing-masing", "coba dekripsi balance_ct milik alice memakai secret.key milik bob (POST /local/inspect/decrypt)"]
- **Hasil diharapkan:** `{"alice_acuan": "50000", "bob_acuan": "9000", "lintas_kunci_tidak_pulih": true, "toleransi": 0.05}`
- **Hasil aktual:** `{"alice_raw_value": 49999.999999996704, "alice_galat": {"acuan_decimal": "50000", "raw_value": 49999.999999996704, "e_abs": 3.296e-09, "e_rel": 6.592e-14}, "bob_raw_value": 8999.999999995065, "bob_galat": {"acuan_decimal": "9000", "raw_value": 8999.999999995065, "e_abs": 4.935e-09, "e_rel": 5.483333333333333e-13}, "lintas_kunci_bob_atas_alice": {"decrypted": true, "raw_scalar": 1.986252074385863e+29, "raw_slots": [1.986252074385863e+29, -1.2324196597450221e+30, -2.57890540866574e+30], "selisih_dari_alice": 1.986252074385863e+29}}`
- **Lingkungan:** `{"python": "3.11.3", "tenseal": "0.3.18", "os": "Windows-10-10.0.26300-SP0"}`
- **Contoh JSON (ciphertext dipotong):** ada di field `contoh_json` berkas hasil.

### U03_profil_B

- **Masukan:** `{"akun": [{"user_id": "alice", "topup": 50000}, {"user_id": "bob", "topup": 9000}]}`
- **Langkah:** ["aktifkan dua akun berbeda kunci (alice dan bob) pada profil yang sama", "topup alice 50000 dan bob 9000 lalu cek saldo masing-masing", "coba dekripsi balance_ct milik alice memakai secret.key milik bob (POST /local/inspect/decrypt)"]
- **Hasil diharapkan:** `{"alice_acuan": "50000", "bob_acuan": "9000", "lintas_kunci_tidak_pulih": true, "toleransi": 0.05}`
- **Hasil aktual:** `{"alice_raw_value": 49999.999999999956, "alice_galat": {"acuan_decimal": "50000", "raw_value": 49999.999999999956, "e_abs": 4.4e-11, "e_rel": 8.8e-16}, "bob_raw_value": 9000.000000000044, "bob_galat": {"acuan_decimal": "9000", "raw_value": 9000.000000000044, "e_abs": 4.4e-11, "e_rel": 4.888888888888889e-15}, "lintas_kunci_bob_atas_alice": {"decrypted": true, "raw_scalar": -2.672454532262826e+46, "raw_slots": [-2.672454532262826e+46, 1.3739617128553154e+46, -2.1848069593505743e+46], "selisih_dari_alice": 2.672454532262826e+46}}`
- **Lingkungan:** `{"python": "3.11.3", "tenseal": "0.3.18", "os": "Windows-10-10.0.26300-SP0"}`
- **Contoh JSON (ciphertext dipotong):** ada di field `contoh_json` berkas hasil.

## U04 — Topup berulang (bulat dan desimal) dibandingkan penjumlahan acuan

### U04_profil_A

- **Masukan:** `{"user_id": "alice", "topup_berulang": ["50000", "12500.75", "37499.25"]}`
- **Langkah:** ["aktifkan alice dengan saldo awal 0", "lakukan topup berturut-turut: 50000, 12500.75, dan 37499.25", "bandingkan hasil dekripsi mentah tiap langkah terhadap penjumlahan acuan Decimal"]
- **Hasil diharapkan:** `{"saldo_akhir_acuan": "100000.00", "toleransi": 0.05}`
- **Hasil aktual:** `{"rangkaian_topup": [{"nominal": "50000", "acuan_decimal": "50000", "raw_value": 49999.99999998583, "e_abs": 1.417e-08, "e_rel": 2.834e-13}, {"nominal": "12500.75", "acuan_decimal": "62500.75", "raw_value": 62500.749999976215, "e_abs": 2.3785e-08, "e_rel": 3.8055543333479997e-13}, {"nominal": "37499.25", "acuan_decimal": "100000.00", "raw_value": 99999.99999996262, "e_abs": 3.738e-08, "e_rel": 3.738e-13}], "raw_value": 99999.99999996262, "galat_akhir": {"e_abs": 3.738e-08, "e_rel": 3.738e-13}}`
- **Lingkungan:** `{"python": "3.11.3", "tenseal": "0.3.18", "os": "Windows-10-10.0.26300-SP0"}`
- **Contoh JSON (ciphertext dipotong):** ada di field `contoh_json` berkas hasil.

### U04_profil_B

- **Masukan:** `{"user_id": "alice", "topup_berulang": ["50000", "12500.75", "37499.25"]}`
- **Langkah:** ["aktifkan alice dengan saldo awal 0", "lakukan topup berturut-turut: 50000, 12500.75, dan 37499.25", "bandingkan hasil dekripsi mentah tiap langkah terhadap penjumlahan acuan Decimal"]
- **Hasil diharapkan:** `{"saldo_akhir_acuan": "100000.00", "toleransi": 0.05}`
- **Hasil aktual:** `{"rangkaian_topup": [{"nominal": "50000", "acuan_decimal": "50000", "raw_value": 50000.000000000146, "e_abs": 1.46e-10, "e_rel": 2.92e-15}, {"nominal": "12500.75", "acuan_decimal": "62500.75", "raw_value": 62500.750000000044, "e_abs": 4.4e-11, "e_rel": 7.039915521013748e-16}, {"nominal": "37499.25", "acuan_decimal": "100000.00", "raw_value": 99999.99999999997, "e_abs": 3e-11, "e_rel": 3e-16}], "raw_value": 99999.99999999997, "galat_akhir": {"e_abs": 3e-11, "e_rel": 3e-16}}`
- **Lingkungan:** `{"python": "3.11.3", "tenseal": "0.3.18", "os": "Windows-10-10.0.26300-SP0"}`
- **Contoh JSON (ciphertext dipotong):** ada di field `contoh_json` berkas hasil.

## U05 — Diskon persentase, potongan tetap, dan kombinasi; tagihan, saldo, riwayat

### U05_profil_A

- **Masukan:** `{"user_id": "alice", "topup_awal": "200000", "transaksi": [{"jenis": "persentase", "product_id": "P001", "quantity": "2", "discount_code": "HEMAT10"}, {"jenis": "potongan_tetap", "product_id": "P002", "quantity": "3", "discount_code": "POTONG500"}, {"jenis": "kombinasi", "product_id": "P001", "quantity": "2", "discount_code": "KOMBO"}]}`
- **Langkah:** ["aktifkan alice dan topup 200000", "lakukan tiga transaksi terpisah: HEMAT10 (persentase), POTONG500 (potongan tetap), dan KOMBO (kombinasi)", "periksa tagihan, saldo akhir, serta seluruh isi riwayat GetTransact"]
- **Hasil diharapkan:** `{"saldo_akhir_acuan": "132000.0", "jumlah_riwayat": 3, "toleransi": 0.05}`
- **Hasil aktual:** `{"transaksi": [{"jenis_diskon": "persentase", "transaction_id": "20aeba126b594cf5bb15f6c28cde03e6", "product_id": "P001", "quantity": "2", "discount_code": "HEMAT10", "tagihan": {"acuan_decimal": "22500.0", "raw_value": 22500.000542420046, "e_abs": 0.000542420046, "e_rel": 2.41075576e-08}, "saldo": {"acuan_decimal": "177500.0", "raw_value": 177499.99945756665, "e_abs": 0.00054243335, "e_rel": 3.055962535211268e-09}}, {"jenis_diskon": "potongan_tetap", "transaction_id": "ac70a642d8244f17ae6a2ec7ba89072e", "product_id": "P002", "quantity": "3", "discount_code": "POTONG500", "tagihan": {"acuan_decimal": "23500", "raw_value": 23499.999995988404, "e_abs": 4.011596e-06, "e_rel": 1.7070621276595744e-10}, "saldo": {"acuan_decimal": "154000.0", "raw_value": 153999.99946157823, "e_abs": 0.00053842177, "e_rel": 3.4962452597402597e-09}}, {"jenis_diskon": "kombinasi", "transaction_id": "c9329cc41d244e059bb1874438eac6b1", "product_id": "P001", "quantity": "2", "discount_code": "KOMBO", "tagihan": {"acuan_decimal": "22000.0", "raw_value": 22000.00015297124, "e_abs": 0.00015297124, "e_rel": 6.9532381818181815e-09}, "saldo": {"acuan_decimal": "132000.0", "raw_value": 131999.99930860705, "e_abs": 0.00069139295, "e_rel": 5.237825378787879e-09}}], "raw_value": 131999.99930860705, "riwayat_count": 3, "riwayat": [{"transaction_id": "20aeba126b594cf5bb15f6c28cde03e6", "metadata": {"recovery_ok": true, "product_id": "P001", "product_name": "Arabica Coffee 250g", "quantity_rounded": 2, "discount_code …`
- **Lingkungan:** `{"python": "3.11.3", "tenseal": "0.3.18", "os": "Windows-10-10.0.26300-SP0"}`
- **Contoh JSON (ciphertext dipotong):** ada di field `contoh_json` berkas hasil.

### U05_profil_B

- **Masukan:** `{"user_id": "alice", "topup_awal": "200000", "transaksi": [{"jenis": "persentase", "product_id": "P001", "quantity": "2", "discount_code": "HEMAT10"}, {"jenis": "potongan_tetap", "product_id": "P002", "quantity": "3", "discount_code": "POTONG500"}, {"jenis": "kombinasi", "product_id": "P001", "quantity": "2", "discount_code": "KOMBO"}]}`
- **Langkah:** ["aktifkan alice dan topup 200000", "lakukan tiga transaksi terpisah: HEMAT10 (persentase), POTONG500 (potongan tetap), dan KOMBO (kombinasi)", "periksa tagihan, saldo akhir, serta seluruh isi riwayat GetTransact"]
- **Hasil diharapkan:** `{"saldo_akhir_acuan": "132000.0", "jumlah_riwayat": 3, "toleransi": 0.05}`
- **Hasil aktual:** `{"transaksi": [{"jenis_diskon": "persentase", "transaction_id": "0768a8d168dd4dd1a4611f9c066d6d1b", "product_id": "P001", "quantity": "2", "discount_code": "HEMAT10", "tagihan": {"acuan_decimal": "22500.0", "raw_value": 22500.000001139244, "e_abs": 1.139244e-06, "e_rel": 5.0633066666666664e-11}, "saldo": {"acuan_decimal": "177500.0", "raw_value": 177499.99999886093, "e_abs": 1.13907e-06, "e_rel": 6.417295774647887e-12}}, {"jenis_diskon": "potongan_tetap", "transaction_id": "6d1d6462c1224124b72980ff2738302c", "product_id": "P002", "quantity": "3", "discount_code": "POTONG500", "tagihan": {"acuan_decimal": "23500", "raw_value": 23500.00000000701, "e_abs": 7.01e-09, "e_rel": 2.9829787234042555e-13}, "saldo": {"acuan_decimal": "154000.0", "raw_value": 153999.9999988539, "e_abs": 1.1461e-06, "e_rel": 7.442207792207793e-12}}, {"jenis_diskon": "kombinasi", "transaction_id": "97e4ad64e89243e68d3ccca942a6f53a", "product_id": "P001", "quantity": "2", "discount_code": "KOMBO", "tagihan": {"acuan_decimal": "22000.0", "raw_value": 22000.000001113796, "e_abs": 1.113796e-06, "e_rel": 5.062709090909091e-11}, "saldo": {"acuan_decimal": "132000.0", "raw_value": 131999.99999774015, "e_abs": 2.25985e-06, "e_rel": 1.7120075757575758e-11}}], "raw_value": 131999.99999774015, "riwayat_count": 3, "riwayat": [{"transaction_id": "0768a8d168dd4dd1a4611f9c066d6d1b", "metadata": {"recovery_ok": true, "product_id": "P001", "product_name": "Arabica Coffee 250g", "quantity_rounded": 2, "discount_code": "HEMA …`
- **Lingkungan:** `{"python": "3.11.3", "tenseal": "0.3.18", "os": "Windows-10-10.0.26300-SP0"}`
- **Contoh JSON (ciphertext dipotong):** ada di field `contoh_json` berkas hasil.

## U06 — Tagihan melebihi saldo; server tetap mengurangi, klien mendeteksi saldo negatif

### U06_profil_A

- **Masukan:** `{"user_id": "alice", "topup": "10000", "product_id": "P001", "quantity": 2}`
- **Langkah:** ["aktifkan alice dan topup 10000", "beli P001 (harga 12500) sebanyak 2 tanpa diskon (tagihan 25000 > saldo 10000)", "verifikasi server tetap mengurangi saldo menjadi sekitar -15000 dan klien menandai is_negative=True"]
- **Hasil diharapkan:** `{"tagihan_acuan": "25000", "saldo_acuan": "-15000", "is_negative": true, "toleransi": 0.05}`
- **Hasil aktual:** `{"tagihan": {"acuan_decimal": "25000", "raw_value": 24999.99989218592, "e_abs": 0.00010781408, "e_rel": 4.3125632e-09}, "transact_is_negative": true, "raw_value": -14999.9998921897, "is_negative": true, "galat_saldo": {"acuan_decimal": "-15000", "raw_value": -14999.9998921897, "e_abs": 0.0001078103, "e_rel": 7.187353333333333e-09}}`
- **Lingkungan:** `{"python": "3.11.3", "tenseal": "0.3.18", "os": "Windows-10-10.0.26300-SP0"}`
- **Contoh JSON (ciphertext dipotong):** ada di field `contoh_json` berkas hasil.

### U06_profil_B

- **Masukan:** `{"user_id": "alice", "topup": "10000", "product_id": "P001", "quantity": 2}`
- **Langkah:** ["aktifkan alice dan topup 10000", "beli P001 (harga 12500) sebanyak 2 tanpa diskon (tagihan 25000 > saldo 10000)", "verifikasi server tetap mengurangi saldo menjadi sekitar -15000 dan klien menandai is_negative=True"]
- **Hasil diharapkan:** `{"tagihan_acuan": "25000", "saldo_acuan": "-15000", "is_negative": true, "toleransi": 0.05}`
- **Hasil aktual:** `{"tagihan": {"acuan_decimal": "25000", "raw_value": 24999.999996800732, "e_abs": 3.199268e-06, "e_rel": 1.2797072e-10}, "transact_is_negative": true, "raw_value": -14999.999996800901, "is_negative": true, "galat_saldo": {"acuan_decimal": "-15000", "raw_value": -14999.999996800901, "e_abs": 3.199099e-06, "e_rel": 2.1327326666666667e-10}}`
- **Lingkungan:** `{"python": "3.11.3", "tenseal": "0.3.18", "os": "Windows-10-10.0.26300-SP0"}`
- **Contoh JSON (ciphertext dipotong):** ada di field `contoh_json` berkas hasil.

## U07 — Perkalian beruntun melewati kapasitas; level dan skala tiap tahap

### U07_profil_A

- **Masukan:** `{"x": 1000.0, "pengali": 1.5, "toleransi": 0.05}`
- **Langkah:** ["enkripsi x", "kalikan berulang dengan Enc(pengali), relinearize dan rescale", "catat level, skala, dan hasil dekripsi tiap tahap"]
- **Hasil diharapkan:** `{"perkalian_berhasil": 2, "perkalian_berikutnya": "ditolak pustaka atau galat > toleransi"}`
- **Hasil aktual:** `{"tahap": [{"perkalian_ke": 0, "level": 2, "skala_log2": 36.0, "acuan": 1000.0, "dekripsi": 1000.0000000249715, "galat_absolut": 2.4971541279228404e-08}, {"perkalian_ke": 1, "level": 1, "skala_log2": 36.000005159467754, "acuan": 1500.0, "dekripsi": 1499.9999591970145, "galat_absolut": 4.080298549524741e-05}, {"perkalian_ke": 2, "level": 0, "skala_log2": 36.000027173394024, "acuan": 2250.0, "dekripsi": 2249.999957459721, "galat_absolut": 4.2540279082459165e-05}], "penolakan": {"perkalian_ke": 3, "operasi": "multiply", "pesan": "scale out of bounds"}}`
- **Lingkungan:** `{"python": "3.11.3", "tenseal": "0.3.18", "os": "Windows-10-10.0.26300-SP0"}`

### U07_profil_B

- **Masukan:** `{"x": 1000.0, "pengali": 1.5, "toleransi": 0.05}`
- **Langkah:** ["enkripsi x", "kalikan berulang dengan Enc(pengali), relinearize dan rescale", "catat level, skala, dan hasil dekripsi tiap tahap"]
- **Hasil diharapkan:** `{"perkalian_berhasil": 3, "perkalian_berikutnya": "ditolak pustaka atau galat > toleransi"}`
- **Hasil aktual:** `{"tahap": [{"perkalian_ke": 0, "level": 3, "skala_log2": 45.0, "acuan": 1000.0, "dekripsi": 999.9999999999296, "galat_absolut": 7.037215254968032e-11}, {"perkalian_ke": 1, "level": 2, "skala_log2": 45.00000003896478, "acuan": 1500.0, "dekripsi": 1499.999999923217, "galat_absolut": 7.678295332880225e-08}, {"perkalian_ke": 2, "level": 1, "skala_log2": 45.000000085991246, "acuan": 2250.0, "dekripsi": 2249.9999998180115, "galat_absolut": 1.8198852558271028e-07}, {"perkalian_ke": 3, "level": 0, "skala_log2": 45.00000015720277, "acuan": 3375.0, "dekripsi": 3374.999999654108, "galat_absolut": 3.4589220376801677e-07}], "penolakan": {"perkalian_ke": 4, "operasi": "multiply", "pesan": "scale out of bounds"}}`
- **Lingkungan:** `{"python": "3.11.3", "tenseal": "0.3.18", "os": "Windows-10-10.0.26300-SP0"}`

## U08 — JSON/tipe salah, Base64 tidak valid, biner gagal dimuat (400 tanpa mengubah data); ciphertext termodifikasi yang masih bisa dimuat

### U08_profil_A

- **Masukan:** `{"saldo_awal": 1000, "kasus": ["JSON rusak", "bukan objek JSON", "field hilang", "field tambahan", "tipe angka untuk ciphertext", "tipe angka untuk user_id", "Base64 tidak valid", "string kosong", "byte acak", "ciphertext terpotong", "byte tambahan di ekor", "ciphertext profil lain", "ciphertext level lebih rendah", "public key sebagai ciphertext", "quantity_ct rusak", "metadata_ct rusak", "relin_key rusak", "public_key rusak"]}`
- **Langkah:** ["kirim tiap muatan tidak valid", "bandingkan isi tabel saldo dan riwayat sebelum dan sesudah"]
- **Hasil diharapkan:** `{"status": 400, "data_berubah": false}`
- **Hasil aktual:** `[{"kasus": "JSON rusak", "endpoint": "/api/topup", "status": 400, "pesan": "struktur atau tipe data tidak valid", "data_berubah": false}, {"kasus": "bukan objek JSON", "endpoint": "/api/topup", "status": 400, "pesan": "struktur atau tipe data tidak valid", "data_berubah": false}, {"kasus": "field hilang", "endpoint": "/api/topup", "status": 400, "pesan": "struktur atau tipe data tidak valid", "data_berubah": false}, {"kasus": "field tambahan", "endpoint": "/api/topup", "status": 400, "pesan": "struktur atau tipe data tidak valid", "data_berubah": false}, {"kasus": "tipe angka untuk ciphertext", "endpoint": "/api/topup", "status": 400, "pesan": "struktur atau tipe data tidak valid", "data_berubah": false}, {"kasus": "tipe angka untuk user_id", "endpoint": "/api/topup", "status": 400, "pesan": "struktur atau tipe data tidak valid", "data_berubah": false}, {"kasus": "Base64 tidak valid", "endpoint": "/api/topup", "status": 400, "pesan": "Base64 tidak valid", "data_berubah": false}, {"kasus": "string kosong", "endpoint": "/api/topup", "status": 400, "pesan": "struktur atau tipe data tidak valid", "data_berubah": false}, {"kasus": "byte acak", "endpoint": "/api/topup", "status": 400, "pesan": "panjang objek biner tidak sesuai header SEAL", "data_berubah": false}, {"kasus": "ciphertext terpotong", "endpoint": "/api/topup", "status": 400, "pesan": "panjang objek biner tidak sesuai header SEAL", "data_berubah": false}, {"kasus": "byte tambahan di ekor", "endpoint": "/api/topup", "sta …`
- **Lingkungan:** `{"python": "3.11.3", "tenseal": "0.3.18", "os": "Windows-10-10.0.26300-SP0"}`

### U08_profil_B

- **Masukan:** `{"saldo_awal": 1000, "kasus": ["JSON rusak", "bukan objek JSON", "field hilang", "field tambahan", "tipe angka untuk ciphertext", "tipe angka untuk user_id", "Base64 tidak valid", "string kosong", "byte acak", "ciphertext terpotong", "byte tambahan di ekor", "ciphertext profil lain", "ciphertext level lebih rendah", "public key sebagai ciphertext", "quantity_ct rusak", "metadata_ct rusak", "relin_key rusak", "public_key rusak"]}`
- **Langkah:** ["kirim tiap muatan tidak valid", "bandingkan isi tabel saldo dan riwayat sebelum dan sesudah"]
- **Hasil diharapkan:** `{"status": 400, "data_berubah": false}`
- **Hasil aktual:** `[{"kasus": "JSON rusak", "endpoint": "/api/topup", "status": 400, "pesan": "struktur atau tipe data tidak valid", "data_berubah": false}, {"kasus": "bukan objek JSON", "endpoint": "/api/topup", "status": 400, "pesan": "struktur atau tipe data tidak valid", "data_berubah": false}, {"kasus": "field hilang", "endpoint": "/api/topup", "status": 400, "pesan": "struktur atau tipe data tidak valid", "data_berubah": false}, {"kasus": "field tambahan", "endpoint": "/api/topup", "status": 400, "pesan": "struktur atau tipe data tidak valid", "data_berubah": false}, {"kasus": "tipe angka untuk ciphertext", "endpoint": "/api/topup", "status": 400, "pesan": "struktur atau tipe data tidak valid", "data_berubah": false}, {"kasus": "tipe angka untuk user_id", "endpoint": "/api/topup", "status": 400, "pesan": "struktur atau tipe data tidak valid", "data_berubah": false}, {"kasus": "Base64 tidak valid", "endpoint": "/api/topup", "status": 400, "pesan": "Base64 tidak valid", "data_berubah": false}, {"kasus": "string kosong", "endpoint": "/api/topup", "status": 400, "pesan": "struktur atau tipe data tidak valid", "data_berubah": false}, {"kasus": "byte acak", "endpoint": "/api/topup", "status": 400, "pesan": "panjang objek biner tidak sesuai header SEAL", "data_berubah": false}, {"kasus": "ciphertext terpotong", "endpoint": "/api/topup", "status": 400, "pesan": "panjang objek biner tidak sesuai header SEAL", "data_berubah": false}, {"kasus": "byte tambahan di ekor", "endpoint": "/api/topup", "sta …`
- **Lingkungan:** `{"python": "3.11.3", "tenseal": "0.3.18", "os": "Windows-10-10.0.26300-SP0"}`

### U08_modifikasi_profil_A

- **Masukan:** `{"nominal": 1000, "jumlah_percobaan": 20}`
- **Langkah:** ["balik 1 bit pada ciphertext terserialisasi lalu kirim ke Topup", "tambahkan Enc(999000) ke ciphertext dengan public key saja"]
- **Hasil diharapkan:** `{"catatan": "perubahan yang masih dapat dimuat tidak harus ditolak"}`
- **Hasil aktual:** `{"percobaan_bit": [{"posisi_byte": 110437, "status": 400}, {"posisi_byte": 162961, "status": 200, "dekripsi": -1.0865447731034609e+30, "sesuai_acuan": false}, {"posisi_byte": 210942, "status": 200, "dekripsi": -2.2005478221511605e+29, "sesuai_acuan": false}, {"posisi_byte": 213382, "status": 200, "dekripsi": 2.0390122929419985e+30, "sesuai_acuan": false}, {"posisi_byte": 248870, "status": 200, "dekripsi": -1.2405754961807004e+30, "sesuai_acuan": false}, {"posisi_byte": 304654, "status": 400}, {"posisi_byte": 106116, "status": 200, "dekripsi": -1.0315047838302568e+30, "sesuai_acuan": false}, {"posisi_byte": 310977, "status": 400}, {"posisi_byte": 137743, "status": 200, "dekripsi": 1.808493779321533e+30, "sesuai_acuan": false}, {"posisi_byte": 313779, "status": 200, "dekripsi": 3.0875647753999743e+29, "sesuai_acuan": false}, {"posisi_byte": 236767, "status": 200, "dekripsi": 5.119688867472871e+29, "sesuai_acuan": false}, {"posisi_byte": 242129, "status": 200, "dekripsi": -3.5053661594834975e+29, "sesuai_acuan": false}, {"posisi_byte": 225109, "status": 200, "dekripsi": 3.4710559850066994e+29, "sesuai_acuan": false}, {"posisi_byte": 189472, "status": 200, "dekripsi": 5.6542356020377134e+29, "sesuai_acuan": false}, {"posisi_byte": 284567, "status": 400}, {"posisi_byte": 229306, "status": 200, "dekripsi": 3.775210792466623e+28, "sesuai_acuan": false}, {"posisi_byte": 222816, "status": 200, "dekripsi": 9.935116529665927e+28, "sesuai_acuan": false}, {"posisi_byte": 300041, "status": …`
- **Lingkungan:** `{"python": "3.11.3", "tenseal": "0.3.18", "os": "Windows-10-10.0.26300-SP0"}`

### U08_modifikasi_profil_B

- **Masukan:** `{"nominal": 1000, "jumlah_percobaan": 20}`
- **Langkah:** ["balik 1 bit pada ciphertext terserialisasi lalu kirim ke Topup", "tambahkan Enc(999000) ke ciphertext dengan public key saja"]
- **Hasil diharapkan:** `{"catatan": "perubahan yang masih dapat dimuat tidak harus ditolak"}`
- **Hasil aktual:** `{"percobaan_bit": [{"posisi_byte": 355664, "status": 200, "dekripsi": -3.1284063570681496e+46, "sesuai_acuan": false}, {"posisi_byte": 565761, "status": 200, "dekripsi": -1.7505453938215417e+46, "sesuai_acuan": false}, {"posisi_byte": 757683, "status": 400}, {"posisi_byte": 767443, "status": 200, "dekripsi": 1.7528791377785779e+46, "sesuai_acuan": false}, {"posisi_byte": 909394, "status": 400}, {"posisi_byte": 338380, "status": 200, "dekripsi": 3.8088080645794407e+46, "sesuai_acuan": false}, {"posisi_byte": 464888, "status": 200, "dekripsi": -4.664287835521467e+46, "sesuai_acuan": false}, {"posisi_byte": 860984, "status": 200, "dekripsi": 6.811848528559971e+45, "sesuai_acuan": false}, {"posisi_byte": 882431, "status": 400}, {"posisi_byte": 814352, "status": 400}, {"posisi_byte": 671804, "status": 200, "dekripsi": 3.1608735119730544e+46, "sesuai_acuan": false}, {"posisi_byte": 831139, "status": 200, "dekripsi": 1.6664567366009548e+46, "sesuai_acuan": false}, {"posisi_byte": 805179, "status": 400}, {"posisi_byte": 745508, "status": 400}, {"posisi_byte": 845769, "status": 200, "dekripsi": -5.470059863764821e+46, "sesuai_acuan": false}, {"posisi_byte": 693279, "status": 200, "dekripsi": 3.2961324109006135e+46, "sesuai_acuan": false}, {"posisi_byte": 482347, "status": 200, "dekripsi": 2.1629437525935018e+46, "sesuai_acuan": false}, {"posisi_byte": 233415, "status": 200, "dekripsi": -1.2731502259240729e+46, "sesuai_acuan": false}, {"posisi_byte": 874797, "status": 200, "dekripsi":  …`
- **Lingkungan:** `{"python": "3.11.3", "tenseal": "0.3.18", "os": "Windows-10-10.0.26300-SP0"}`

## U09 — Relinearization key dari pasangan kunci lain

### U09_profil_A

- **Masukan:** `{"p": 12500.0, "q": 2.0, "d": 0.1, "k": 500.0, "acuan": 22000.0}`
- **Langkah:** ["evaluasi tagihan dengan rk sendiri (pembanding)", "ulangi dengan rk pasangan kunci lain"]
- **Hasil diharapkan:** `{"rk_sendiri": "mendekati acuan", "rk_lain": "ditolak pustaka atau tidak sesuai acuan"}`
- **Hasil aktual:** `{"rk_sendiri": {"ditolak": false, "dekripsi": 22000.000061345083}, "rk_lain": {"ditolak": false, "dekripsi": 345900764.06140494}}`
- **Lingkungan:** `{"python": "3.11.3", "tenseal": "0.3.18", "os": "Windows-10-10.0.26300-SP0"}`

### U09_profil_B

- **Masukan:** `{"p": 12500.0, "q": 2.0, "d": 0.1, "k": 500.0, "acuan": 22000.0}`
- **Langkah:** ["evaluasi tagihan dengan rk sendiri (pembanding)", "ulangi dengan rk pasangan kunci lain"]
- **Hasil diharapkan:** `{"rk_sendiri": "mendekati acuan", "rk_lain": "ditolak pustaka atau tidak sesuai acuan"}`
- **Hasil aktual:** `{"rk_sendiri": {"ditolak": false, "dekripsi": 21999.999999559364}, "rk_lain": {"ditolak": false, "dekripsi": -9.997498453881539e+18}}`
- **Lingkungan:** `{"python": "3.11.3", "tenseal": "0.3.18", "os": "Windows-10-10.0.26300-SP0"}`

## U10 — CheckBalance/Topup/Transact untuk akun belum aktif

### U10_profil_A

- **Masukan:** `{"user_id": "ghost"}`
- **Langkah:** ["panggil tiap layanan tanpa Activate"]
- **Hasil diharapkan:** `{"status": 404, "data_berubah": false}`
- **Hasil aktual:** `{"layanan": {"CheckBalance": {"status": 404, "body": {"error": "akun belum aktif"}}, "Topup": {"status": 404, "body": {"error": "akun belum aktif"}}, "Transact": {"status": 404, "body": {"error": "akun belum aktif"}}, "GetTransact": {"status": 404, "body": {"error": "akun belum aktif"}}, "BatchBill": {"status": 404, "body": {"error": "akun belum aktif"}}}, "data_berubah": false}`
- **Lingkungan:** `{"python": "3.11.3", "tenseal": "0.3.18", "os": "Windows-10-10.0.26300-SP0"}`

### U10_profil_B

- **Masukan:** `{"user_id": "ghost"}`
- **Langkah:** ["panggil tiap layanan tanpa Activate"]
- **Hasil diharapkan:** `{"status": 404, "data_berubah": false}`
- **Hasil aktual:** `{"layanan": {"CheckBalance": {"status": 404, "body": {"error": "akun belum aktif"}}, "Topup": {"status": 404, "body": {"error": "akun belum aktif"}}, "Transact": {"status": 404, "body": {"error": "akun belum aktif"}}, "GetTransact": {"status": 404, "body": {"error": "akun belum aktif"}}, "BatchBill": {"status": 404, "body": {"error": "akun belum aktif"}}}, "data_berubah": false}`
- **Lingkungan:** `{"python": "3.11.3", "tenseal": "0.3.18", "os": "Windows-10-10.0.26300-SP0"}`

## Pengujian tambahan

- Galat ≥ 5 rangkaian per profil: selesai — [results/galat_ringkasan.md](results/galat_ringkasan.md)
- Benchmark dua profil (5 pemanasan + 30 pengulangan): selesai — [results/benchmark_ringkasan.md](results/benchmark_ringkasan.md)
- Perbandingan SIMD vs satu per satu: selesai — [results/SIMD_perbandingan.json](results/SIMD_perbandingan.json)
