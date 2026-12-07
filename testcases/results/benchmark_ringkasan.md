# Ringkasan benchmark

- CPU: AMD Ryzen 7 4800H with Radeon Graphics (16 core logis), RAM: 15.4 GiB
- OS: Windows-10-10.0.26300-SP0
- Bahasa/runtime: Python (CPython 3.11.3), TenSEAL 0.3.18
- Timer: time.perf_counter_ns (monotonik); pemanasan 5, pengulangan 30; P95 nearest-rank
- Dijalankan: 2026-12-07T20:42:10+0700

| Profil | N | Modulus chain (bit) | Total bit | Δ | Slot |
|---|---:|---|---:|---|---:|
| A | 8192 | 60, 36, 36, 60 | 192 | 2^36 | 4096 |
| B | 16384 | 60, 45, 45, 45, 60 | 255 | 2^45 | 8192 |

## Waktu

| Metrik | Profil A median (ms) | Profil A P95 (ms) | Profil B median (ms) | Profil B P95 (ms) |
|---|---:|---:|---:|---:|
| Keygen (parameter, sk, pk, rk) | 23.67 | 25.77 | 48.75 | 63.45 |
| Klien: encode + enkripsi skalar | 7.263 | 9.293 | 14.43 | 23.86 |
| Klien: encode + enkripsi metadata | 6.705 | 7.605 | 16.94 | 24.24 |
| Klien: dekripsi + decode (level teratas) | 2.110 | 2.453 | 6.204 | 9.097 |
| Klien: dekripsi + decode (tagihan) | 0.732 | 0.874 | 4.781 | 7.089 |
| Klien: serialisasi + Base64 ciphertext | 19.28 | 24.19 | 39.30 | 64.57 |
| Klien: Base64 + muat ciphertext | 18.80 | 27.46 | 19.88 | 22.73 |
| Server topup: add (×1) | 0.119 | 0.174 | 0.199 | 0.291 |
| Server topup: total evaluasi | 0.135 | 0.214 | 0.213 | 0.315 |
| Server transact: multiply (×2) | 1.282 | 2.396 | 2.732 | 4.303 |
| Server transact: relinearize (×2) | 8.957 | 14.88 | 18.60 | 30.24 |
| Server transact: rescale (×2) | 2.555 | 4.438 | 5.067 | 9.387 |
| Server transact: mod_switch (×3) | 0.389 | 0.751 | 1.025 | 1.431 |
| Server transact: sub (×2) | 0.103 | 0.185 | 0.283 | 0.507 |
| Server transact: total evaluasi (termasuk enkripsi p, 1−d, k) | 41.63 | 62.11 | 67.57 | 119.44 |
| End-to-end Topup | 254.85 | 313.66 | 557.22 | 684.44 |
| End-to-end Transact | 281.47 | 442.17 | 496.21 | 605.50 |

## Ukuran artefak

| Artefak | Profil A biner | Profil A Base64 | Profil B biner | Profil B Base64 |
|---|---:|---:|---:|---:|
| parameter_seal | 86 B (0.08 KiB) | 116 B (0.11 KiB) | 86 B (0.08 KiB) | 116 B (0.11 KiB) |
| secret_key | 223421 B (218.18 KiB) | 297896 B (290.91 KiB) | 592643 B (578.75 KiB) | 790192 B (771.67 KiB) |
| public_key | 448976 B (438.45 KiB) | 598636 B (584.61 KiB) | 1185194 B (1157.42 KiB) | 1580260 B (1543.22 KiB) |
| relin_key | 1334655 B (1303.37 KiB) | 1779540 B (1737.83 KiB) | 4741248 B (4630.12 KiB) | 6321664 B (6173.5 KiB) |
| ciphertext_segar_skalar (nominal/kuantitas/saldo awal) | 316576 B (309.16 KiB) | 422104 B (412.21 KiB) | 923028 B (901.39 KiB) | 1230704 B (1201.86 KiB) |
| ciphertext_metadata_transaksi | 316401 B (308.99 KiB) | 421868 B (411.98 KiB) | 923059 B (901.42 KiB) | 1230748 B (1201.9 KiB) |
| ciphertext_tagihan (setelah 2 perkalian) | 131200 B (128.12 KiB) | 174936 B (170.84 KiB) | 482551 B (471.24 KiB) | 643404 B (628.32 KiB) |
| ciphertext_saldo_tersimpan | 131200 B (128.12 KiB) | 174936 B (170.84 KiB) | 482559 B (471.25 KiB) | 643412 B (628.33 KiB) |
| params.json (berkas klien) | 348 B | - | 357 B | - |

Kompresi serialisasi SEAL: profil A = zstd, profil B = zstd.

Data mentah setiap sampel ada di `benchmark_profil_<P>.json` (field `mentah_ms`).
