from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Sequence

from common import ckks
from client.api_client import ApiClientError, ServerConnectionError
from client.config import ClientConfig, ClientConfigError
from client.crypto import KeyValidationError
from client.keystore import AccountNotFoundError, KeyConflictError, KeyStoreError
from client.service import ClientService, ClientServiceError, ClientValidationError


class CliArgumentError(Exception):
    """Raised when CLI arguments fail parsing."""


class JsonArgumentParser(argparse.ArgumentParser):
    """ArgumentParser that raises CliArgumentError instead of printing plain-text errors."""

    def error(self, message: str) -> None:  # type: ignore[override]
        raise CliArgumentError(message)


def _build_parser() -> JsonArgumentParser:
    global_parent = JsonArgumentParser(add_help=False)
    global_parent.add_argument(
        "--server-url",
        default=argparse.SUPPRESS,
        help="URL dasar server (menimpa CLIENT_SERVER_URL)",
    )
    global_parent.add_argument(
        "--data-dir",
        default=argparse.SUPPRESS,
        help="Direktori data klien lokal (menimpa CLIENT_DATA_DIR)",
    )

    parser = JsonArgumentParser(
        prog="python -m client",
        description="Klien CLI FHE CKKS Shop (JSON-first)",
    )
    parser.add_argument(
        "--server-url",
        default=None,
        help="URL dasar server (menimpa CLIENT_SERVER_URL)",
    )
    parser.add_argument(
        "--data-dir",
        default=None,
        help="Direktori data klien lokal (menimpa CLIENT_DATA_DIR)",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("info", parents=[global_parent], help="Ambil GET /api/info dari server")
    sub.add_parser("catalog", parents=[global_parent], help="Ambil GET /api/catalog dari server")

    p_keygen = sub.add_parser("keygen", parents=[global_parent], help="Bangkitkan kunci CKKS lokal")
    p_keygen.add_argument("--user", required=True, help="user_id akun")
    p_keygen.add_argument("--profile", default=None, help="Profil CKKS (mis. A atau B)")
    p_keygen.add_argument("--force", action="store_true", help="Timpa kunci lama (dengan backup)")

    sub.add_parser("accounts", parents=[global_parent], help="Daftar akun lokal dan akun aktif")

    p_use = sub.add_parser("use", parents=[global_parent], help="Ganti akun aktif lokal")
    p_use.add_argument("--user", required=True, help="user_id akun")

    p_export = sub.add_parser("export-keys", parents=[global_parent], help="Ekspor 4 berkas kunci")
    p_export.add_argument("--user", required=True, help="user_id akun")
    p_export.add_argument("--out-dir", default=None, help="Direktori tujuan ekspor")
    p_export.add_argument(
        "--show-secret",
        action="store_true",
        help="Sertakan teks secret.key pada keluaran JSON CLI",
    )

    p_import = sub.add_parser("import-keys", parents=[global_parent], help="Impor dan validasi 4 berkas kunci")
    p_import.add_argument("--user", required=True, help="user_id akun")
    p_import.add_argument("--in-dir", required=True, help="Direktori sumber 4 berkas kunci")
    p_import.add_argument("--force", action="store_true", help="Timpa kunci lama (dengan backup)")

    p_validate = sub.add_parser("validate-keys", parents=[global_parent], help="Validasi integritas & pasangan kunci")
    p_validate.add_argument("--user", required=True, help="user_id akun")

    p_activate = sub.add_parser("activate", parents=[global_parent], help="Aktivasi akun di server")
    p_activate.add_argument("--user", default=None, help="user_id akun (bawaan: akun aktif)")
    p_activate.add_argument("--profile", default=None, help="Profil CKKS (mis. A atau B)")

    p_balance = sub.add_parser("balance", parents=[global_parent], help="Cek saldo terenkripsi akun")
    p_balance.add_argument("--user", default=None, help="user_id akun (bawaan: akun aktif)")

    p_topup = sub.add_parser("topup", parents=[global_parent], help="Topup saldo terenkripsi")
    p_topup.add_argument("--amount", type=float, required=True, help="Nominal topup (> 0)")
    p_topup.add_argument("--user", default=None, help="user_id akun (bawaan: akun aktif)")

    p_transact = sub.add_parser("transact", parents=[global_parent], help="Lakukan transaksi terenkripsi")
    p_transact.add_argument("--product", required=True, help="ID produk (mis. P001)")
    p_transact.add_argument("--qty", type=float, required=True, help="Kuantitas (> 0)")
    p_transact.add_argument("--discount", default=None, help="Kode diskon opsional")
    p_transact.add_argument("--user", default=None, help="user_id akun (bawaan: akun aktif)")

    p_txs = sub.add_parser("transactions", parents=[global_parent], help="Ambil & dekripsi riwayat transaksi")
    p_txs.add_argument("--user", default=None, help="user_id akun (bawaan: akun aktif)")

    p_dec = sub.add_parser("decrypt-ct", parents=[global_parent], help="Dekripsi ciphertext memakai kunci akun")
    p_dec.add_argument("--user", required=True, help="user_id akun pemilik kunci")
    ct_group = p_dec.add_mutually_exclusive_group(required=True)
    ct_group.add_argument("--ct", default=None, help="Ciphertext Base64 (atau '-' untuk baca dari stdin)")
    ct_group.add_argument("--ct-file", default=None, help="Berkas berisi ciphertext Base64")
    p_dec.add_argument("--slots", type=int, default=3, help="Jumlah slot yang ditampilkan")

    p_raw = sub.add_parser("raw-log", parents=[global_parent], help="Lihat log dekripsi mentah lokal")
    p_raw.add_argument("--user", default=None, help="Filter berdasarkan user_id")
    p_raw.add_argument("--limit", type=int, default=None, help="Batas jumlah entri terakhir")

    return parser


def _dispatch(service: ClientService, args: argparse.Namespace) -> Any:
    cmd = args.command
    if cmd == "info":
        return service.get_info()
    if cmd == "catalog":
        return service.get_catalog()
    if cmd == "keygen":
        return service.keygen(args.user, args.profile, overwrite=args.force)
    if cmd == "accounts":
        return service.list_accounts()
    if cmd == "use":
        return service.use_account(args.user)
    if cmd == "export-keys":
        return service.export_keys(
            args.user, dest_dir=args.out_dir, include_secret=args.show_secret
        )
    if cmd == "import-keys":
        return service.import_keys(
            args.user, source_dir=args.in_dir, overwrite=args.force
        )
    if cmd == "validate-keys":
        return service.validate_keys(args.user)
    if cmd == "activate":
        return service.activate(user_id=args.user, profile_name=args.profile)
    if cmd == "balance":
        return service.check_balance(user_id=args.user)
    if cmd == "topup":
        return service.topup(args.amount, user_id=args.user)
    if cmd == "transact":
        return service.transact(
            args.product,
            args.qty,
            discount_code=args.discount,
            user_id=args.user,
        )
    if cmd == "transactions":
        return service.get_transactions(user_id=args.user)
    if cmd == "decrypt-ct":
        if args.ct_file is not None:
            ct_b64 = Path(args.ct_file).read_text(encoding="utf-8").strip()
        elif args.ct == "-":
            ct_b64 = sys.stdin.read().strip()
        else:
            ct_b64 = args.ct
        return service.decrypt_ciphertext_with_account(
            args.user, ct_b64, slots=args.slots
        )
    if cmd == "raw-log":
        entries = service.read_raw_log(user_id=args.user, limit=args.limit)
        return {"count": len(entries), "entries": entries}
    raise CliArgumentError(f"subcommand tidak dikenal: {cmd}")


def _print_json(payload: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    try:
        args = parser.parse_args(list(argv) if argv is not None else None)
        config = ClientConfig.from_env(
            server_url=getattr(args, "server_url", None),
            data_dir=getattr(args, "data_dir", None),
        )
        with ClientService(config) as service:
            data = _dispatch(service, args)
        _print_json({"ok": True, "command": args.command, "data": data})
        return 0
    except CliArgumentError as exc:
        _print_json({"ok": False, "error": str(exc), "code": "CLI_ARGUMENT_ERROR"})
        return 2
    except (ClientConfigError, ClientValidationError, ClientServiceError) as exc:
        _print_json({"ok": False, "error": str(exc), "code": "CLIENT_ERROR"})
        return 2
    except KeyConflictError as exc:
        _print_json({"ok": False, "error": str(exc), "code": "KEY_CONFLICT"})
        return 3
    except AccountNotFoundError as exc:
        _print_json({"ok": False, "error": str(exc), "code": "ACCOUNT_NOT_FOUND"})
        return 4
    except (KeyValidationError, ckks.InvalidArtifact) as exc:
        _print_json({"ok": False, "error": str(exc), "code": "KEY_VALIDATION_ERROR"})
        return 5
    except KeyStoreError as exc:
        _print_json({"ok": False, "error": str(exc), "code": "KEYSTORE_ERROR"})
        return 5
    except ServerConnectionError as exc:
        _print_json({"ok": False, "error": str(exc), "code": "SERVER_UNREACHABLE"})
        return 6
    except ApiClientError as exc:
        payload: dict[str, Any] = {
            "ok": False,
            "error": exc.user_message,
            "code": f"HTTP_{exc.status_code}",
            "status_code": exc.status_code,
        }
        if exc.details:
            payload["details"] = exc.details
        _print_json(payload)
        return 7
