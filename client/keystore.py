from __future__ import annotations

import json
import os
import shutil
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from client.config import validate_user_id
from client.crypto import (
    KEY_FILE_NAMES,
    KeyBundle,
    KeyValidationError,
    load_and_validate_bundle,
)

if os.name == "nt":
    import msvcrt
else:
    import fcntl


# Base exception for local keystore operations.
class KeyStoreError(Exception):
    pass


# Raised when attempting to overwrite an existing key directory without overwrite=True.
class KeyConflictError(KeyStoreError):
    pass


# Raised when a requested local account or its key files do not exist.
class AccountNotFoundError(KeyStoreError):
    pass


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _backup_timestamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _chmod_if_posix(path: Path, mode: int) -> None:
    if os.name == "posix":
        os.chmod(path, mode)


def _atomic_write_text(path: Path, content: str, mode: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=str(path.parent),
        prefix=f".{path.name}.",
        suffix=".tmp",
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        if mode is not None:
            _chmod_if_posix(tmp_path, mode)
        os.replace(tmp_path, path)
    except BaseException:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


# Manages local per-account CKKS key files and accounts.json with file locking.
class KeyStore:

    def __init__(self, data_dir: Path | str) -> None:
        self.data_dir = Path(data_dir)
        self.keys_root = self.data_dir / "keys"
        self.accounts_path = self.data_dir / "accounts.json"
        self.lock_path = self.data_dir / ".lock"

    def _ensure_base_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.keys_root.mkdir(parents=True, exist_ok=True)
        _chmod_if_posix(self.keys_root, 0o700)

    # Acquire a cross-process exclusive file lock on CLIENT_DATA_DIR/.lock.
    @contextmanager
    def lock(self) -> Iterator[None]:
        self._ensure_base_dirs()
        with open(self.lock_path, "a+b") as lock_file:
            if os.name == "nt":
                lock_file.seek(0, os.SEEK_END)
                if lock_file.tell() == 0:
                    lock_file.write(b"\0")
                    lock_file.flush()
                lock_file.seek(0)
                msvcrt.locking(lock_file.fileno(), msvcrt.LK_LOCK, 1)
                try:
                    yield
                finally:
                    lock_file.seek(0)
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)

    def _account_dir(self, user_id: str) -> Path:
        validate_user_id(user_id)
        return self.keys_root / user_id

    def _read_registry_unlocked(self) -> dict[str, Any]:
        if not self.accounts_path.exists():
            return {"active_user_id": None, "accounts": {}}
        try:
            data = json.loads(self.accounts_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise KeyStoreError(f"gagal membaca {self.accounts_path.name}: {exc}") from exc
        if not isinstance(data, dict) or not isinstance(data.get("accounts"), dict):
            raise KeyStoreError("struktur accounts.json tidak valid")
        return {
            "active_user_id": data.get("active_user_id"),
            "accounts": dict(data["accounts"]),
        }

    def _write_registry_unlocked(self, registry: dict[str, Any]) -> None:
        content = json.dumps(registry, indent=2, ensure_ascii=False) + "\n"
        _atomic_write_text(self.accounts_path, content, mode=0o600)

    def _archive_existing_dir_unlocked(self, key_dir: Path, user_id: str) -> Path:
        stamp = _backup_timestamp()
        backup_dir = self.keys_root / f"{user_id}.bak.{stamp}"
        counter = 1
        while backup_dir.exists():
            backup_dir = self.keys_root / f"{user_id}.bak.{stamp}_{counter}"
            counter += 1
        shutil.move(str(key_dir), str(backup_dir))
        _chmod_if_posix(backup_dir, 0o700)
        return backup_dir

    def _write_key_files_unlocked(self, user_id: str, file_texts: dict[str, str]) -> Path:
        key_dir = self._account_dir(user_id)
        key_dir.mkdir(parents=True, exist_ok=True)
        _chmod_if_posix(key_dir, 0o700)
        for filename in KEY_FILE_NAMES:
            _atomic_write_text(key_dir / filename, file_texts[filename], mode=0o600)
        return key_dir

    def _read_key_files(self, key_dir: Path) -> dict[str, str]:
        if not key_dir.is_dir():
            raise AccountNotFoundError(f"direktori kunci tidak ditemukan: {key_dir}")
        texts: dict[str, str] = {}
        missing = [name for name in KEY_FILE_NAMES if not (key_dir / name).is_file()]
        if missing:
            raise KeyValidationError(
                f"berkas kunci tidak lengkap ({', '.join(missing)} hilang di {key_dir})"
            )
        for name in KEY_FILE_NAMES:
            texts[name] = (key_dir / name).read_text(encoding="utf-8")
        return texts

    def has_keys(self, user_id: str) -> bool:
        key_dir = self._account_dir(user_id)
        return key_dir.is_dir() and all((key_dir / name).is_file() for name in KEY_FILE_NAMES)

    # Persist a KeyBundle into keys/<user_id>/ and update accounts.json atomically.
    def save_account_keys(
        self,
        user_id: str,
        bundle: KeyBundle,
        *,
        activated: bool = False,
        overwrite: bool = False,
        set_active: bool = False,
    ) -> dict[str, Any]:
        validate_user_id(user_id)
        file_texts = bundle.to_file_texts()
        with self.lock():
            registry = self._read_registry_unlocked()
            key_dir = self._account_dir(user_id)
            backup_dir: Path | None = None
            if key_dir.exists():
                if not overwrite:
                    raise KeyConflictError(
                        f"kunci untuk akun '{user_id}' sudah ada; gunakan overwrite=True (--force) untuk menimpa"
                    )
                backup_dir = self._archive_existing_dir_unlocked(key_dir, user_id)

            self._write_key_files_unlocked(user_id, file_texts)
            now = _utc_now_iso()
            existing = registry["accounts"].get(user_id, {})
            entry = {
                "user_id": user_id,
                "profile": bundle.profile.name,
                "key_dir": f"keys/{user_id}",
                "activated": bool(activated),
                "created_at": existing.get("created_at", now),
                "updated_at": now,
            }
            registry["accounts"][user_id] = entry
            if set_active:
                registry["active_user_id"] = user_id
            self._write_registry_unlocked(registry)

        result = dict(entry)
        result["is_active"] = registry["active_user_id"] == user_id
        if backup_dir is not None:
            result["backup_dir"] = str(backup_dir)
        return result

    # Load and validate the KeyBundle stored exclusively for user_id.
    def load_account_bundle(
        self, user_id: str, *, verify_crypto: bool = False
    ) -> KeyBundle:
        validate_user_id(user_id)
        registry = self._read_registry_unlocked()
        key_dir = self._account_dir(user_id)
        if not key_dir.is_dir():
            raise AccountNotFoundError(
                f"kunci lokal untuk akun '{user_id}' belum tersedia"
            )
        texts = self._read_key_files(key_dir)
        account_meta = registry["accounts"].get(user_id)
        expected_profile = (
            account_meta.get("profile") if isinstance(account_meta, dict) else None
        )
        return load_and_validate_bundle(
            params_text=texts["params.json"],
            secret_key_b64=texts["secret.key"],
            public_key_b64=texts["public.key"],
            relin_key_b64=texts["relin.key"],
            expected_profile=expected_profile,
            verify_crypto=verify_crypto,
        )

    def get_active_user_id(self) -> str | None:
        registry = self._read_registry_unlocked()
        active = registry.get("active_user_id")
        return str(active) if isinstance(active, str) and active else None

    # Return all registered accounts with their active status.
    def list_accounts(self) -> dict[str, Any]:
        registry = self._read_registry_unlocked()
        active_id = registry.get("active_user_id")
        accounts_list = []
        for user_id in sorted(registry["accounts"]):
            raw = registry["accounts"][user_id]
            accounts_list.append(
                {
                    "user_id": raw["user_id"],
                    "profile": raw["profile"],
                    "key_dir": raw["key_dir"],
                    "activated": bool(raw.get("activated", False)),
                    "is_active": user_id == active_id,
                    "created_at": raw.get("created_at"),
                    "updated_at": raw.get("updated_at"),
                }
            )
        return {
            "active_user_id": active_id,
            "accounts": accounts_list,
        }

    # Switch active_user_id after verifying the account's local keys exist and load.
    def set_active_account(self, user_id: str) -> dict[str, Any]:
        validate_user_id(user_id)
        with self.lock():
            registry = self._read_registry_unlocked()
            entry = registry["accounts"].get(user_id)
            if not isinstance(entry, dict):
                raise AccountNotFoundError(
                    f"akun '{user_id}' tidak terdaftar di keystore lokal"
                )
            # Structural check ensures keys exist and match profile before switching
            texts = self._read_key_files(self._account_dir(user_id))
            load_and_validate_bundle(
                params_text=texts["params.json"],
                secret_key_b64=texts["secret.key"],
                public_key_b64=texts["public.key"],
                relin_key_b64=texts["relin.key"],
                expected_profile=entry.get("profile"),
                verify_crypto=False,
            )
            registry["active_user_id"] = user_id
            entry["updated_at"] = _utc_now_iso()
            self._write_registry_unlocked(registry)
            result = dict(entry)
            result["is_active"] = True
            return result

    # Update local activation flag for user_id in accounts.json.
    def mark_activated(
        self, user_id: str, *, activated: bool = True, set_active: bool = True
    ) -> dict[str, Any]:
        validate_user_id(user_id)
        with self.lock():
            registry = self._read_registry_unlocked()
            entry = registry["accounts"].get(user_id)
            if not isinstance(entry, dict):
                raise AccountNotFoundError(
                    f"akun '{user_id}' tidak terdaftar di keystore lokal"
                )
            entry["activated"] = bool(activated)
            entry["updated_at"] = _utc_now_iso()
            if set_active:
                registry["active_user_id"] = user_id
            self._write_registry_unlocked(registry)
            result = dict(entry)
            result["is_active"] = registry["active_user_id"] == user_id
            return result

    # Delete a local account from accounts.json and remove its key directory.
    def delete_account(self, user_id: str) -> dict[str, Any]:
        validate_user_id(user_id)
        with self.lock():
            registry = self._read_registry_unlocked()
            entry = registry["accounts"].get(user_id)
            key_dir = self._account_dir(user_id)
            if not isinstance(entry, dict) and not key_dir.exists():
                raise AccountNotFoundError(
                    f"akun '{user_id}' tidak terdaftar di keystore lokal"
                )
            was_active = registry.get("active_user_id") == user_id
            if isinstance(entry, dict):
                del registry["accounts"][user_id]
            if was_active:
                registry["active_user_id"] = None
            self._write_registry_unlocked(registry)
            if key_dir.exists():
                shutil.rmtree(key_dir)
            return {
                "user_id": user_id,
                "deleted": True,
                "was_active": was_active,
                "active_user_id": registry["active_user_id"],
            }

    # Validate and export the 4 key files for user_id, hiding secret.key text unless requested.
    def export_keys(
        self,
        user_id: str,
        dest_dir: Path | str | None = None,
        *,
        include_secret: bool = False,
    ) -> dict[str, Any]:
        validate_user_id(user_id)
        key_dir = self._account_dir(user_id)
        texts = self._read_key_files(key_dir)
        bundle = load_and_validate_bundle(
            params_text=texts["params.json"],
            secret_key_b64=texts["secret.key"],
            public_key_b64=texts["public.key"],
            relin_key_b64=texts["relin.key"],
            verify_crypto=False,
        )

        written_files: list[str] = []
        dest_path: Path | None = None
        if dest_dir is not None:
            dest_path = Path(dest_dir)
            dest_path.mkdir(parents=True, exist_ok=True)
            for filename in KEY_FILE_NAMES:
                target = dest_path / filename
                mode = 0o600 if filename == "secret.key" else 0o644
                _atomic_write_text(target, texts[filename], mode=mode)
                written_files.append(str(target))

        exported_texts: dict[str, str] = {
            "params.json": texts["params.json"],
            "public.key": texts["public.key"],
            "relin.key": texts["relin.key"],
        }
        if include_secret:
            exported_texts["secret.key"] = texts["secret.key"]

        return {
            "user_id": user_id,
            "profile": bundle.profile.name,
            "dest_dir": str(dest_path) if dest_path is not None else None,
            "files": written_files,
            "secret_included": bool(include_secret),
            "texts": exported_texts,
        }

    # Validate and import a 4-file key bundle from directory or raw texts.
    def import_keys(
        self,
        user_id: str,
        *,
        source_dir: Path | str | None = None,
        texts: dict[str, str] | None = None,
        overwrite: bool = False,
        verify_crypto: bool = True,
        set_active: bool = True,
    ) -> dict[str, Any]:
        validate_user_id(user_id)
        if (source_dir is None) == (texts is None):
            raise KeyStoreError(
                "harus menyediakan tepat satu dari source_dir atau texts saat impor kunci"
            )

        if source_dir is not None:
            raw_texts = self._read_key_files(Path(source_dir))
        else:
            assert texts is not None
            missing = [name for name in KEY_FILE_NAMES if name not in texts]
            if missing:
                raise KeyValidationError(
                    f"data impor kekurangan berkas wajib: {', '.join(missing)}"
                )
            raw_texts = {name: texts[name] for name in KEY_FILE_NAMES}

        bundle = load_and_validate_bundle(
            params_text=raw_texts["params.json"],
            secret_key_b64=raw_texts["secret.key"],
            public_key_b64=raw_texts["public.key"],
            relin_key_b64=raw_texts["relin.key"],
            verify_crypto=verify_crypto,
        )

        # Normalize key files so stored artifacts are clean Base64/JSON while preserving metadata
        normalized_texts = {
            "params.json": raw_texts["params.json"],
            "secret.key": raw_texts["secret.key"].strip(),
            "public.key": raw_texts["public.key"].strip(),
            "relin.key": raw_texts["relin.key"].strip(),
        }

        with self.lock():
            registry = self._read_registry_unlocked()
            key_dir = self._account_dir(user_id)
            backup_dir: Path | None = None
            if key_dir.exists():
                if not overwrite:
                    raise KeyConflictError(
                        f"kunci untuk akun '{user_id}' sudah ada; gunakan overwrite=True (--force) untuk menimpa"
                    )
                backup_dir = self._archive_existing_dir_unlocked(key_dir, user_id)

            self._write_key_files_unlocked(user_id, normalized_texts)
            now = _utc_now_iso()
            existing = registry["accounts"].get(user_id, {})
            entry = {
                "user_id": user_id,
                "profile": bundle.profile.name,
                "key_dir": f"keys/{user_id}",
                "activated": bool(existing.get("activated", False)),
                "created_at": existing.get("created_at", now),
                "updated_at": now,
            }
            registry["accounts"][user_id] = entry
            if set_active:
                registry["active_user_id"] = user_id
            self._write_registry_unlocked(registry)

        result = dict(entry)
        result["is_active"] = registry["active_user_id"] == user_id
        if backup_dir is not None:
            result["backup_dir"] = str(backup_dir)
        return result
