"""Satu perintah untuk mengulang seluruh pengujian dan membuat ringkasan U01-U10.

    python -m scripts.run_tests            # semua tes pytest + ringkasan U01-U10
    python -m scripts.run_tests --u-only   # hanya tes U01-U10
    python -m scripts.run_tests --all      # + pengujian galat + benchmark dua profil (lama)

Server tidak perlu dijalankan terpisah: tes menjalankan server dan klien sendiri dengan
database dan keystore sementara, jadi `data/` tidak tersentuh.

Ringkasan ditulis ke testcases/RINGKASAN_PENGUJIAN.md. Hasil rinci per skenario dan profil
ada di testcases/results/<ID>_profil_<P>.json (masukan, langkah, diharapkan, aktual).
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "testcases" / "results"
SUMMARY = ROOT / "testcases" / "RINGKASAN_PENGUJIAN.md"
U_TEST_FILES = ["tests/test_u01_u06.py", "tests/test_u07_depth.py", "tests/test_u08_invalid.py",
                "tests/test_u09_wrong_relin.py", "tests/test_u10_inactive.py"]

SCENARIOS = {
    "U01": "Aktivasi dengan enkripsi nol, lalu CheckBalance mendekati nol",
    "U02": "Restart klien dan server, impor kunci lama, saldo dan riwayat tetap terdekripsi",
    "U03": "Dua akun dengan kunci berbeda; kunci akun 2 tidak memulihkan ciphertext akun 1",
    "U04": "Topup berulang (bulat dan desimal) dibandingkan penjumlahan acuan",
    "U05": "Diskon persentase, potongan tetap, dan kombinasi; tagihan, saldo, riwayat",
    "U06": "Tagihan melebihi saldo; server tetap mengurangi, klien mendeteksi saldo negatif",
    "U07": "Perkalian beruntun melewati kapasitas; level dan skala tiap tahap",
    "U08": "JSON/tipe salah, Base64 tidak valid, biner gagal dimuat (400 tanpa mengubah data); "
           "ciphertext termodifikasi yang masih bisa dimuat",
    "U09": "Relinearization key dari pasangan kunci lain",
    "U10": "CheckBalance/Topup/Transact untuk akun belum aktif",
}
TEST_ID = re.compile(r"test_u(\d{2})_")
PARAM = re.compile(r"\[(\w+)\]$")


def run_pytest(targets: list[str]) -> tuple[int, dict]:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        junit = Path(tmp) / "junit.xml"
        cmd = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--junitxml={junit}", *targets]
        print("$", " ".join(cmd), flush=True)
        code = subprocess.call(cmd, cwd=ROOT)
        outcomes: dict[tuple[str, str], list[str]] = defaultdict(list)
        totals = {"lulus": 0, "gagal": 0, "dilewati": 0}
        if junit.exists():
            for case in ET.parse(junit).getroot().iter("testcase"):
                name = case.get("name", "")
                failed = case.find("failure") is not None or case.find("error") is not None
                skipped = case.find("skipped") is not None
                status = "GAGAL" if failed else "dilewati" if skipped else "lulus"
                totals["gagal" if failed else "dilewati" if skipped else "lulus"] += 1
                match = TEST_ID.search(name)
                if match:
                    param = PARAM.search(name)
                    outcomes[(f"U{match.group(1)}", param.group(1) if param else "-")].append(status)
    return code, {"total": totals, "u": outcomes}


def compact(value, limit=900) -> str:
    text = json.dumps(value, ensure_ascii=False)
    return text if len(text) <= limit else text[:limit] + " …"


def result_files(scenario: str) -> list[Path]:
    return sorted(RESULTS.glob(f"{scenario}_profil_*.json")) + sorted(RESULTS.glob(f"{scenario}_*_profil_*.json"))


def write_summary(report: dict, extras: list[str]) -> None:
    outcomes = report["u"]
    profiles = sorted({p for (_, p) in outcomes} - {"-"}) or ["A", "B"]
    lines = [
        "# Ringkasan pengujian U01–U10",
        "",
        f"Dibangkitkan oleh `python -m scripts.run_tests` pada {time.strftime('%Y-%m-%d %H:%M:%S %z')}.",
        f"Total tes pytest: {report['total']['lulus']} lulus, {report['total']['gagal']} gagal, "
        f"{report['total']['dilewati']} dilewati.",
        "",
        "| ID | Skenario | " + " | ".join(f"Profil {p}" for p in profiles) + " | Berkas hasil |",
        "|---|---|" + "---|" * len(profiles) + "---|",
    ]
    for scenario, title in SCENARIOS.items():
        cells = []
        for p in profiles:
            statuses = outcomes.get((scenario, p), [])
            cells.append("belum dijalankan" if not statuses else "GAGAL" if "GAGAL" in statuses else "lulus")
        files = ", ".join(f"[{f.name}](results/{f.name})" for f in result_files(scenario))
        lines.append(f"| {scenario} | {title} | " + " | ".join(cells) + f" | {files or '-'} |")

    lines += ["", "Kolom status berasal dari pytest (asersi terhadap hasil yang diharapkan dan toleransi).",
              "Rincian di bawah dikutip dari berkas hasil; teks panjang dipotong, versi lengkap ada di berkasnya.", ""]
    for scenario, title in SCENARIOS.items():
        lines += [f"## {scenario} — {title}", ""]
        for path in result_files(scenario):
            data = json.loads(path.read_text(encoding="utf-8"))
            lines += [f"### {path.stem}", "",
                      f"- **Masukan:** `{compact(data.get('masukan'))}`",
                      f"- **Langkah:** {compact(data.get('langkah'))}",
                      f"- **Hasil diharapkan:** `{compact(data.get('diharapkan'))}`",
                      f"- **Hasil aktual:** `{compact(data.get('aktual'), 1500)}`",
                      f"- **Lingkungan:** `{compact(data.get('lingkungan'))}`"]
            if "contoh_json" in data:
                lines.append("- **Contoh JSON (ciphertext dipotong):** ada di field `contoh_json` berkas hasil.")
            lines.append("")
    if extras:
        lines += ["## Pengujian tambahan", ""] + [f"- {e}" for e in extras] + [""]
    SUMMARY.write_text("\n".join(lines), encoding="utf-8")
    print(f"Ringkasan ditulis ke {SUMMARY.relative_to(ROOT)}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--u-only", action="store_true", help="hanya tes U01-U10")
    parser.add_argument("--all", action="store_true", help="tambahkan pengujian galat dan benchmark")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    code, report = run_pytest(U_TEST_FILES if args.u_only else ["tests"])
    extras = []
    if args.all:
        for module, label, output in [
            ("scripts.error_analysis", "Galat ≥ 5 rangkaian per profil", "results/galat_ringkasan.md"),
            ("scripts.benchmark", "Benchmark dua profil (5 pemanasan + 30 pengulangan)", "results/benchmark_ringkasan.md"),
            ("scripts.compare_simd", "Perbandingan SIMD vs satu per satu", "results/SIMD_perbandingan.json"),
        ]:
            print("$", sys.executable, "-m", module, flush=True)
            sub = subprocess.call([sys.executable, "-m", module], cwd=ROOT)
            extras.append(f"{label}: {'selesai' if sub == 0 else f'GAGAL (kode {sub})'} — [{output}]({output})")
            code = code or sub
    write_summary(report, extras)
    return code


if __name__ == "__main__":
    sys.exit(main())
