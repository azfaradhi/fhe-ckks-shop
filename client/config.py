from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from common import ckks

USER_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class ClientConfigError(ValueError):
    """Raised when client configuration or identifier validation fails."""


def validate_user_id(user_id: str) -> str:
    """Validate that user_id matches the server's allowed pattern."""
    if not isinstance(user_id, str) or not USER_ID_PATTERN.fullmatch(user_id):
        raise ClientConfigError(
            "user_id harus berupa 1-64 karakter alfanumerik, '_' atau '-'"
        )
    return user_id


def validate_profile_name(profile_name: str) -> str:
    """Validate that profile_name exists in configured CKKS profiles."""
    profiles = ckks.load_profiles()
    if not isinstance(profile_name, str) or profile_name not in profiles:
        supported = ", ".join(sorted(profiles))
        raise ClientConfigError(
            f"profil CKKS tidak dikenal: {profile_name!r} (tersedia: {supported})"
        )
    return profile_name


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise ClientConfigError(f"nilai {name} harus berupa angka: {raw!r}") from exc


@dataclass(frozen=True)
class ClientConfig:
    """Runtime configuration for the CKKS shop client."""

    server_url: str = "http://127.0.0.1:8000"
    data_dir: Path = ckks.ROOT / "data" / "client"
    default_profile: str = "A"
    http_timeout: float = 30.0
    id_tolerance: float = 0.01
    negative_threshold: float = -0.01

    def __post_init__(self) -> None:
        if not isinstance(self.server_url, str) or not self.server_url.strip():
            raise ClientConfigError("CLIENT_SERVER_URL tidak boleh kosong")
        validate_profile_name(self.default_profile)
        if self.http_timeout <= 0:
            raise ClientConfigError("CLIENT_HTTP_TIMEOUT harus lebih besar dari 0")
        if self.id_tolerance < 0:
            raise ClientConfigError("CLIENT_ID_TOLERANCE tidak boleh negatif")
        if self.negative_threshold > 0:
            raise ClientConfigError("CLIENT_NEGATIVE_THRESHOLD tidak boleh positif")

    @classmethod
    def from_env(
        cls,
        *,
        server_url: str | None = None,
        data_dir: str | Path | None = None,
        default_profile: str | None = None,
    ) -> ClientConfig:
        """Build a ClientConfig from environment variables with optional overrides."""
        resolved_url = (
            server_url
            if server_url is not None
            else os.environ.get("CLIENT_SERVER_URL") or "http://127.0.0.1:8000"
        )
        env_dir = os.environ.get("CLIENT_DATA_DIR")
        resolved_dir = Path(
            data_dir
            if data_dir is not None
            else (env_dir if env_dir else ckks.ROOT / "data" / "client")
        )
        resolved_profile = (
            default_profile
            if default_profile is not None
            else os.environ.get("CLIENT_DEFAULT_PROFILE") or "A"
        )
        return cls(
            server_url=resolved_url.rstrip("/"),
            data_dir=resolved_dir,
            default_profile=resolved_profile,
            http_timeout=_env_float("CLIENT_HTTP_TIMEOUT", 30.0),
            id_tolerance=_env_float("CLIENT_ID_TOLERANCE", 0.01),
            negative_threshold=_env_float("CLIENT_NEGATIVE_THRESHOLD", -0.01),
        )
