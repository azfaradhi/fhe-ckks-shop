from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any

from common import ckks
from client.api_client import ApiClient
from client.config import ClientConfig, validate_profile_name, validate_user_id
from client.crypto import CKKSCipher, generate_key_bundle
from client.keystore import KeyStore, _chmod_if_posix, _utc_now_iso


# Raised when a client-side validation or state rule fails before/after API calls.
class ClientServiceError(Exception):
    pass


# Raised when user inputs (amount, quantity, product, discount) fail pre-encryption checks.
class ClientValidationError(ClientServiceError):
    pass


# Return a readable Base64 snippet with head...tail without mutating short strings.
def snippet_b64(ct_b64: str, head: int = 16, tail: int = 12) -> str:
    if len(ct_b64) <= head + tail + 3:
        return ct_b64
    return f"{ct_b64[:head]}...{ct_b64[-tail:]}"


def _validate_positive_finite(value: float, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ClientValidationError(f"{label} harus berupa angka")
    num = float(value)
    if not math.isfinite(num) or num <= 0:
        raise ClientValidationError(f"{label} harus berupa angka finite lebih besar dari 0")
    return num


# Orchestrates client cryptography, local keystore, HTTP API calls, and raw decryption logging.
class ClientService:

    def __init__(
        self,
        config: ClientConfig | None = None,
        *,
        keystore: KeyStore | None = None,
        api_client: ApiClient | None = None,
    ) -> None:
        self.config = config or ClientConfig.from_env()
        self.keystore = keystore or KeyStore(self.config.data_dir)
        self._owns_api = api_client is None
        self.api = api_client or ApiClient(self.config)
        self.raw_log_path = self.keystore.data_dir / "raw_decryptions.jsonl"

    def __enter__(self) -> ClientService:
        return self

    def __exit__(self, *exc_info: Any) -> None:
        self.close()

    def close(self) -> None:
        if self._owns_api:
            self.api.close()

    def _resolve_user_id(self, user_id: str | None) -> str:
        if user_id is not None:
            return validate_user_id(user_id)
        active = self.keystore.get_active_user_id()
        if not active:
            raise ClientServiceError(
                "belum ada akun aktif; tentukan user_id atau pilih akun aktif terlebih dahulu"
            )
        return validate_user_id(active)

    def _append_raw_log(
        self,
        *,
        user_id: str,
        profile: str,
        operation: str,
        transaction_id: str | None = None,
        raw_value: float | None = None,
        raw_slots: list[float] | None = None,
        is_negative: bool | None = None,
        recovery_warnings: list[str] | None = None,
    ) -> None:
        entry = {
            "timestamp": _utc_now_iso(),
            "user_id": user_id,
            "profile": profile,
            "operation": operation,
            "transaction_id": transaction_id,
            "raw_value": raw_value,
            "raw_slots": raw_slots,
            "is_negative": is_negative,
            "recovery_warnings": recovery_warnings or [],
        }
        line = json.dumps(entry, ensure_ascii=False, allow_nan=False) + "\n"
        with self.keystore.lock():
            flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND
            fd = os.open(self.raw_log_path, flags, 0o600)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    handle.write(line)
                    handle.flush()
                    os.fsync(handle.fileno())
            finally:
                _chmod_if_posix(self.raw_log_path, 0o600)

    # Read entries from local raw_decryptions.jsonl, optionally filtered by user_id and limit.
    def read_raw_log(
        self, *, user_id: str | None = None, limit: int | None = None
    ) -> list[dict[str, Any]]:
        if user_id is not None:
            validate_user_id(user_id)
        if not self.raw_log_path.exists():
            return []
        entries: list[dict[str, Any]] = []
        with self.keystore.lock():
            lines = self.raw_log_path.read_text(encoding="utf-8").splitlines()
        for raw_line in lines:
            if not raw_line.strip():
                continue
            item = json.loads(raw_line)
            if user_id is not None and item.get("user_id") != user_id:
                continue
            entries.append(item)
        if limit is not None and limit >= 0:
            entries = entries[-limit:] if limit > 0 else []
        return entries

    # --- Server metadata helpers ---

    def get_info(self) -> dict[str, Any]:
        return self.api.get_info()

    def get_catalog(self) -> dict[str, Any]:
        return self.api.get_catalog()

    # --- Local key & account management ---

    def keygen(
        self,
        user_id: str,
        profile_name: str | None = None,
        *,
        set_active: bool = True,
        overwrite: bool = False,
    ) -> dict[str, Any]:
        validate_user_id(user_id)
        target_profile = validate_profile_name(
            profile_name if profile_name is not None else self.config.default_profile
        )
        bundle = generate_key_bundle(target_profile)
        return self.keystore.save_account_keys(
            user_id,
            bundle,
            activated=False,
            overwrite=overwrite,
            set_active=set_active,
        )

    def list_accounts(self) -> dict[str, Any]:
        return self.keystore.list_accounts()

    def use_account(self, user_id: str) -> dict[str, Any]:
        return self.keystore.set_active_account(user_id)

    def delete_account(self, user_id: str) -> dict[str, Any]:
        return self.keystore.delete_account(user_id)

    def export_keys(
        self,
        user_id: str,
        dest_dir: Path | str | None = None,
        *,
        include_secret: bool = False,
    ) -> dict[str, Any]:
        return self.keystore.export_keys(
            user_id, dest_dir=dest_dir, include_secret=include_secret
        )

    def import_keys(
        self,
        user_id: str,
        *,
        source_dir: Path | str | None = None,
        texts: dict[str, str] | None = None,
        overwrite: bool = False,
        set_active: bool = True,
    ) -> dict[str, Any]:
        return self.keystore.import_keys(
            user_id,
            source_dir=source_dir,
            texts=texts,
            overwrite=overwrite,
            verify_crypto=True,
            set_active=set_active,
        )

    def validate_keys(self, user_id: str) -> dict[str, Any]:
        validate_user_id(user_id)
        bundle = self.keystore.load_account_bundle(user_id, verify_crypto=True)
        return {
            "user_id": user_id,
            "profile": bundle.profile.name,
            "valid": True,
            "pk_sk_verified": True,
            "rk_sk_verified": True,
        }

    # --- Shop operations ---

    def activate(
        self, user_id: str | None = None, profile_name: str | None = None
    ) -> dict[str, Any]:
        resolved = self._resolve_user_id(user_id)
        has_local_keys = self.keystore.has_keys(resolved)
        if has_local_keys:
            bundle = self.keystore.load_account_bundle(resolved, verify_crypto=False)
            if profile_name is not None:
                validate_profile_name(profile_name)
                if profile_name != bundle.profile.name:
                    raise ClientServiceError(
                        f"kunci lokal akun '{resolved}' memakai profil '{bundle.profile.name}', "
                        f"tidak cocok dengan profil yang diminta '{profile_name}'"
                    )
        else:
            target_profile = validate_profile_name(
                profile_name if profile_name is not None else self.config.default_profile
            )
            bundle = generate_key_bundle(target_profile)

        zero_ct = CKKSCipher.encrypt_scalar(bundle, 0.0)
        pub = bundle.public_payload()
        resp = self.api.activate(
            resolved,
            pub["params"],
            pub["public_key"],
            pub["relin_key"],
            zero_ct,
        )

        # Persist keys / mark activated only after server accepts with 201
        if has_local_keys:
            self.keystore.mark_activated(resolved, activated=True, set_active=True)
        else:
            self.keystore.save_account_keys(
                resolved, bundle, activated=True, overwrite=False, set_active=True
            )

        balance_ct = resp["balance_ct"]
        raw_balance = CKKSCipher.decrypt_scalar(bundle, balance_ct)
        is_negative = raw_balance < self.config.negative_threshold
        self._append_raw_log(
            user_id=resolved,
            profile=bundle.profile.name,
            operation="activate",
            raw_value=raw_balance,
            is_negative=is_negative,
        )
        return {
            "user_id": resolved,
            "profile": resp.get("profile", bundle.profile.name),
            "status": resp.get("status", "activated"),
            "activated": True,
            "balance": {
                "raw_value": raw_balance,
                "is_negative": is_negative,
                "ct_b64": balance_ct,
                "snippet": snippet_b64(balance_ct),
            },
        }

    def check_balance(self, user_id: str | None = None) -> dict[str, Any]:
        resolved = self._resolve_user_id(user_id)
        bundle = self.keystore.load_account_bundle(resolved, verify_crypto=False)
        resp = self.api.get_balance(resolved)
        balance_ct = resp["balance_ct"]
        raw_balance = CKKSCipher.decrypt_scalar(bundle, balance_ct)
        is_negative = raw_balance < self.config.negative_threshold
        self._append_raw_log(
            user_id=resolved,
            profile=bundle.profile.name,
            operation="balance",
            raw_value=raw_balance,
            is_negative=is_negative,
        )
        return {
            "user_id": resolved,
            "profile": bundle.profile.name,
            "balance": {
                "raw_value": raw_balance,
                "is_negative": is_negative,
                "ct_b64": balance_ct,
                "snippet": snippet_b64(balance_ct),
            },
        }

    def topup(self, amount: float, user_id: str | None = None) -> dict[str, Any]:
        valid_amount = _validate_positive_finite(amount, "nominal topup")
        resolved = self._resolve_user_id(user_id)
        bundle = self.keystore.load_account_bundle(resolved, verify_crypto=False)
        amount_ct = CKKSCipher.encrypt_scalar(bundle, valid_amount)
        resp = self.api.topup(resolved, amount_ct)
        balance_ct = resp["balance_ct"]
        raw_balance = CKKSCipher.decrypt_scalar(bundle, balance_ct)
        is_negative = raw_balance < self.config.negative_threshold
        self._append_raw_log(
            user_id=resolved,
            profile=bundle.profile.name,
            operation="topup",
            raw_value=raw_balance,
            is_negative=is_negative,
        )
        return {
            "user_id": resolved,
            "profile": bundle.profile.name,
            "amount": valid_amount,
            "amount_ct": {
                "ct_b64": amount_ct,
                "snippet": snippet_b64(amount_ct),
            },
            "balance": {
                "raw_value": raw_balance,
                "is_negative": is_negative,
                "ct_b64": balance_ct,
                "snippet": snippet_b64(balance_ct),
            },
        }

    def transact(
        self,
        product_id: str,
        quantity: float,
        discount_code: str | None = None,
        user_id: str | None = None,
    ) -> dict[str, Any]:
        valid_qty = _validate_positive_finite(quantity, "kuantitas")
        if not isinstance(product_id, str) or not product_id.strip():
            raise ClientValidationError("product_id tidak boleh kosong")
        if discount_code is not None and not isinstance(discount_code, str):
            raise ClientValidationError("discount_code harus berupa teks atau None")

        resolved = self._resolve_user_id(user_id)
        bundle = self.keystore.load_account_bundle(resolved, verify_crypto=False)
        catalog = self.api.get_catalog()

        products = {p["product_id"]: p for p in catalog.get("products", [])}
        product = products.get(product_id)
        if product is None:
            raise ClientValidationError(
                f"produk '{product_id}' tidak ditemukan di katalog server"
            )

        discount: dict[str, Any] | None = None
        if discount_code is not None:
            discounts = {d["code"]: d for d in catalog.get("discounts", [])}
            discount = discounts.get(discount_code)
            if discount is None:
                raise ClientValidationError(
                    f"kode diskon '{discount_code}' tidak ditemukan di katalog server"
                )

        product_num_id = int(product["numeric_id"])
        discount_num_id = int(discount["numeric_id"]) if discount is not None else 0

        quantity_ct = CKKSCipher.encrypt_scalar(bundle, valid_qty)
        metadata_ct = CKKSCipher.encrypt_vector(
            bundle, [float(product_num_id), valid_qty, float(discount_num_id)]
        )
        resp = self.api.transact(
            resolved, product_id, discount_code, quantity_ct, metadata_ct
        )

        tx_id = resp["transaction_id"]
        bill_ct = resp["bill_ct"]
        balance_ct = resp["balance_ct"]
        raw_bill = CKKSCipher.decrypt_scalar(bundle, bill_ct)
        raw_balance = CKKSCipher.decrypt_scalar(bundle, balance_ct)
        is_negative = raw_balance < self.config.negative_threshold

        self._append_raw_log(
            user_id=resolved,
            profile=bundle.profile.name,
            operation="transact_bill",
            transaction_id=tx_id,
            raw_value=raw_bill,
        )
        self._append_raw_log(
            user_id=resolved,
            profile=bundle.profile.name,
            operation="transact_balance",
            transaction_id=tx_id,
            raw_value=raw_balance,
            is_negative=is_negative,
        )

        return {
            "user_id": resolved,
            "profile": bundle.profile.name,
            "transaction_id": tx_id,
            "product_id": product_id,
            "product_name": product["name"],
            "discount_code": discount_code,
            "quantity": valid_qty,
            "quantity_ct": {
                "ct_b64": quantity_ct,
                "snippet": snippet_b64(quantity_ct),
            },
            "metadata_ct": {
                "ct_b64": metadata_ct,
                "snippet": snippet_b64(metadata_ct),
            },
            "bill": {
                "raw_value": raw_bill,
                "ct_b64": bill_ct,
                "snippet": snippet_b64(bill_ct),
            },
            "balance": {
                "raw_value": raw_balance,
                "is_negative": is_negative,
                "ct_b64": balance_ct,
                "snippet": snippet_b64(balance_ct),
            },
        }

    def get_transactions(self, user_id: str | None = None) -> dict[str, Any]:
        resolved = self._resolve_user_id(user_id)
        bundle = self.keystore.load_account_bundle(resolved, verify_crypto=False)
        resp = self.api.get_transactions(resolved)
        rows = resp.get("transactions", [])
        if not rows:
            return {
                "user_id": resolved,
                "profile": bundle.profile.name,
                "count": 0,
                "transactions": [],
            }

        catalog = self.api.get_catalog()
        items: list[dict[str, Any]] = []
        for row in rows:
            tx_id = row["transaction_id"]
            bill_ct = row["bill_ct"]
            metadata_ct = row["metadata_ct"]

            # Recover bill per item without failing the entire list on one bad item
            bill_ok = True
            bill_error: str | None = None
            raw_bill: float | None = None
            try:
                raw_bill = CKKSCipher.decrypt_scalar(bundle, bill_ct)
            except (ckks.InvalidArtifact, ValueError, RuntimeError) as exc:
                bill_ok = False
                bill_error = str(exc)

            if bill_ok:
                self._append_raw_log(
                    user_id=resolved,
                    profile=bundle.profile.name,
                    operation="history_bill",
                    transaction_id=tx_id,
                    raw_value=raw_bill,
                )
            else:
                self._append_raw_log(
                    user_id=resolved,
                    profile=bundle.profile.name,
                    operation="history_bill",
                    transaction_id=tx_id,
                    raw_value=None,
                    recovery_warnings=[bill_error or "gagal mendekripsi bill_ct"],
                )

            # Recover metadata per item without failing the entire list on one bad item
            try:
                meta_recovered = CKKSCipher.recover_metadata(
                    bundle,
                    metadata_ct,
                    catalog,
                    tolerance=self.config.id_tolerance,
                )
            except (ckks.InvalidArtifact, ValueError, RuntimeError) as exc:
                meta_recovered = {
                    "recovery_ok": False,
                    "warnings": [f"gagal mendekripsi metadata_ct: {exc}"],
                    "raw_slots": [],
                    "product_numeric_id": None,
                    "product_id": None,
                    "product_name": None,
                    "quantity": None,
                    "quantity_rounded": None,
                    "discount_numeric_id": None,
                    "discount_code": None,
                }

            self._append_raw_log(
                user_id=resolved,
                profile=bundle.profile.name,
                operation="history_metadata",
                transaction_id=tx_id,
                raw_slots=meta_recovered.get("raw_slots"),
                recovery_warnings=meta_recovered.get("warnings"),
            )

            items.append(
                {
                    "transaction_id": tx_id,
                    "created_at": row.get("created_at"),
                    "bill": {
                        "ok": bill_ok,
                        "error": bill_error,
                        "raw_value": raw_bill,
                        "ct_b64": bill_ct,
                        "snippet": snippet_b64(bill_ct),
                    },
                    "metadata": {
                        **meta_recovered,
                        "ct_b64": metadata_ct,
                        "snippet": snippet_b64(metadata_ct),
                    },
                }
            )

        return {
            "user_id": resolved,
            "profile": bundle.profile.name,
            "count": len(items),
            "transactions": items,
        }

    # Attempt to decrypt an arbitrary ciphertext using user_id's local key (U03 cross-key test).
    def decrypt_ciphertext_with_account(
        self, user_id: str, ct_b64: str, *, slots: int = 3
    ) -> dict[str, Any]:
        validate_user_id(user_id)
        if slots < 1:
            raise ClientValidationError("jumlah slot harus >= 1")
        bundle = self.keystore.load_account_bundle(user_id, verify_crypto=False)
        snippet = snippet_b64(ct_b64)
        try:
            raw_slots = CKKSCipher.decrypt_slots(bundle, ct_b64)[:slots]
        except (ckks.InvalidArtifact, ValueError, RuntimeError) as exc:
            self._append_raw_log(
                user_id=user_id,
                profile=bundle.profile.name,
                operation="inspect",
                raw_slots=[],
                recovery_warnings=[str(exc)],
            )
            return {
                "user_id": user_id,
                "profile": bundle.profile.name,
                "decrypted": False,
                "error": str(exc),
                "slots": [],
                "scalar": None,
                "ct_snippet": snippet,
            }

        if any(not math.isfinite(val) for val in raw_slots):
            err_msg = "hasil dekripsi mengandung nilai non-finite (inf/nan)"
            self._append_raw_log(
                user_id=user_id,
                profile=bundle.profile.name,
                operation="inspect",
                raw_slots=[],
                recovery_warnings=[err_msg],
            )
            return {
                "user_id": user_id,
                "profile": bundle.profile.name,
                "decrypted": False,
                "error": err_msg,
                "slots": [],
                "scalar": None,
                "ct_snippet": snippet,
            }

        self._append_raw_log(
            user_id=user_id,
            profile=bundle.profile.name,
            operation="inspect",
            raw_value=raw_slots[0] if raw_slots else None,
            raw_slots=raw_slots,
        )
        return {
            "user_id": user_id,
            "profile": bundle.profile.name,
            "decrypted": True,
            "error": None,
            "slots": raw_slots,
            "scalar": raw_slots[0] if raw_slots else None,
            "ct_snippet": snippet,
        }
